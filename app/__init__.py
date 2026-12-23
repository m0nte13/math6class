"""Фабрика приложения Flask."""
import logging
import os
import sqlite3

from flask import Flask, g, jsonify, render_template, request
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import DEV_SECRET_KEY, Config
from .extensions import csrf, db, login_manager


@event.listens_for(Engine, "connect")
def _sqlite_foreign_keys(dbapi_connection, _record):
    """В SQLite внешние ключи по умолчанию выключены: включаем для каскадов."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(config_class=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class or Config)

    if app.config["SECRET_KEY"] == DEV_SECRET_KEY and not app.testing:
        # С известным ключом любой может подделать сессию и войти как учитель,
        # поэтому без SECRET_KEY сайт запускается только в режиме разработки.
        if not app.debug:
            raise RuntimeError(
                "SECRET_KEY не задан. Создайте файл .env (см. .env.example) или задайте "
                "переменную окружения SECRET_KEY. Для локальной разработки: flask run --debug"
            )
        logging.getLogger(__name__).warning(
            "SECRET_KEY не задан в .env — используется небезопасный ключ для разработки!"
        )

    if app.config["TRUSTED_PROXIES"]:
        n = app.config["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.blueprint_login_views["teacher"] = "auth.login_teacher"
    login_manager.login_message = "Заполните форму, чтобы открыть эту страницу."
    login_manager.login_message_category = "warning"
    login_manager.session_protection = "basic"

    from .models import User

    @login_manager.user_loader
    def load_user(user_id):
        pk = user_id.split(":", 1)[0]
        if not pk.isascii() or not pk.isdecimal():
            return None
        user = db.session.get(User, int(pk))
        if user and user.get_id() == user_id:
            return user
        return None

    from .auth import bp as auth_bp
    from .main import bp as main_bp
    from .student import bp as student_bp
    from .teacher import bp as teacher_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(teacher_bp)

    from .cli import register_cli
    from .ratelimit import init_rate_limits

    init_rate_limits(app)
    register_cli(app)
    _register_template_helpers(app)
    _register_error_handlers(app)
    _register_security_headers(app)

    with app.app_context():
        from .student_profiles import merge_previous_student_sessions

        db.create_all()
        merge_previous_student_sessions()
        _sync_nickname_keys()
        _forget_login_ips()

    return app


def _forget_login_ips():
    """Стирает IP-адреса и данные браузера, записанные в журнал до отказа от их хранения."""
    from .models import LoginLog

    if LoginLog.query.filter((LoginLog.ip.isnot(None)) | (LoginLog.user_agent.isnot(None))).first():
        LoginLog.query.update({"ip": None, "user_agent": None})
        db.session.commit()


def _sync_nickname_keys():
    """Пересчитывает ключи никнеймов, если правило сравнения изменилось (например, ё = е)."""
    from .models import User

    changed = False
    for user in User.query.all():
        if user.is_student_session:
            continue
        key = User.make_key(user.nickname)
        if user.nickname_key != key:
            user.nickname_key = key
            changed = True
    if changed:
        db.session.commit()


def _register_template_helpers(app):
    from .grading import describe_answer, describe_correct
    from .site_content import SITE
    from .utils import format_dt, format_duration, format_number, grade_for

    app.add_template_filter(format_dt, "dt")
    app.add_template_filter(format_duration, "duration")
    app.add_template_filter(format_number, "num")

    def url_with(**changes):
        """Текущий URL с изменёнными параметрами (для сортировки и пагинации)."""
        from flask import url_for

        args = request.args.to_dict()
        args.update({k: v for k, v in changes.items() if v is not None})
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    @app.context_processor
    def inject_globals():
        return {
            "site": SITE,
            "grade_for": grade_for,
            "describe_answer": describe_answer,
            "describe_correct": describe_correct,
            "url_with": url_with,
        }


def _register_error_handlers(app):
    messages = {
        400: ("Некорректный запрос", "Возможно, устарела форма. Обновите страницу и попробуйте снова."),
        403: ("Доступ запрещён", "У вас нет прав на эту страницу."),
        404: ("Страница не найдена", "Проверьте адрес или вернитесь на главную."),
        413: ("Файл слишком большой", "Максимальный размер картинки — 5 МБ."),
        429: ("Слишком много запросов", "Подождите немного и обновите страницу."),
        500: ("Ошибка сервера", "Что-то пошло не так. Попробуйте позже."),
    }

    def handler(error):
        code = getattr(error, "code", 500) or 500
        title, text = messages.get(code, messages[500])
        if code == 500:
            db.session.rollback()
        headers = {}
        if code == 429:
            headers["Retry-After"] = str(getattr(g, "retry_after", 60))
        # Автосохранение теста ждёт JSON, а не HTML-страницу
        if request.is_json:
            return jsonify(ok=False, error=f"{title}. {text}"), code, headers
        return render_template("errors.html", code=code, title=title, text=text), code, headers

    for code in messages:
        app.register_error_handler(code, handler)


# Откуда браузеру разрешено загружать ресурсы: только с нашего сервера.
# Встроенные (inline) скрипты запрещены: даже если злоумышленник как-то
# вставит <script> в страницу, браузер его не выполнит. Сторонних доменов нет,
# поэтому IP-адреса учеников не уходят зарубежным сервисам (152-ФЗ).
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self' data:",
    "img-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


def _register_security_headers(app):
    @app.after_request
    def add_headers(response):
        headers = response.headers
        headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "same-origin")
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if request.is_secure:
            # Браузер будет открывать сайт только по HTTPS
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        # Личные страницы не кэшируем: на общем школьном компьютере
        # следующий ученик не увидит чужие результаты кнопкой «Назад»
        if request.blueprint in ("teacher", "student") and "Cache-Control" not in headers:
            headers["Cache-Control"] = "no-store"
        return response
