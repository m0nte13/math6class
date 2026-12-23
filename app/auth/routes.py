"""Начало работы ученика, вход учителя и выход."""
from datetime import timedelta
from secrets import token_hex

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user

from ..extensions import db
from ..models import LoginLog, User
from ..security import is_login_blocked, is_safe_next, record_login_failure
from ..student_profiles import student_profile
from ..utils import client_ip, utcnow
from . import bp
from .forms import StudentDetailsForm, TeacherLoginForm


def _home_for(user):
    return url_for("teacher.dashboard") if user.is_teacher else url_for("student.dashboard")


def _log_login(user, success):
    # В журнал пишем только кто и когда входил: IP-адреса и браузер не храним (152-ФЗ).
    # Текст неудачной попытки входа не сохраняем.
    db.session.add(
        LoginLog(
            nickname=user.nickname if user else "неизвестный логин",
            user_id=user.id if user else None,
            success=success,
        )
    )
    # Срок хранения журнала ограничен
    days = current_app.config["LOGIN_LOG_RETENTION_DAYS"]
    LoginLog.query.filter(LoginLog.created_at < utcnow() - timedelta(days=days)).delete()
    db.session.commit()


@bp.route("/login/teacher", methods=["GET", "POST"])
def login_teacher():
    if current_user.is_authenticated:
        return redirect(_home_for(current_user))
    form = TeacherLoginForm()
    if form.validate_on_submit():
        ip = client_ip(request)
        if is_login_blocked("teacher", ip):
            minutes = current_app.config["LOGIN_WINDOW_MINUTES"]
            flash(f"Слишком много неудачных попыток входа. Попробуйте через {minutes} минут.", "danger")
            return render_template("auth/login_teacher.html", form=form), 429
        teachers = User.query.filter_by(role=User.ROLE_TEACHER)
        nickname = current_app.config["TEACHER_NICKNAME"]
        if nickname:
            teachers = teachers.filter_by(nickname_key=User.make_key(nickname))
        candidates = teachers.limit(2).all()
        user = candidates[0] if len(candidates) == 1 else None
        if user and user.check_password(form.password.data):
            login_user(user)
            user.last_login_at = utcnow()
            _log_login(user, True)
            target = request.args.get("next")
            return redirect(target if is_safe_next(target) else _home_for(user))
        record_login_failure("teacher", ip)
        _log_login(None, False)
        flash("Не удалось войти. Проверьте пароль.", "danger")
    return render_template("auth/login_teacher.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_home_for(current_user))
    form = StudentDetailsForm()
    if form.validate_on_submit():
        student = student_profile(form.full_name, form.school_class.data)
        session["student_browser"] = token_hex(16)
        login_user(student)
        target = request.args.get("next")
        return redirect(target if is_safe_next(target) else _home_for(student))
    return render_template("auth/login_student.html", form=form)


@bp.route("/logout", methods=["POST"])
def logout():
    logout_user()
    session.pop("student_browser", None)
    flash("Сеанс завершён.", "info")
    return redirect(url_for("main.index"))
