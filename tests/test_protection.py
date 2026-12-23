"""Защита: ограничение частоты запросов, заголовки безопасности, подмена IP, SECRET_KEY."""
import pytest

from app import create_app
from app.config import DEV_SECRET_KEY, TestConfig
from app.extensions import db

from .conftest import use_student_session


def _make_app(tmp_path, **overrides):
    attrs = {"UPLOAD_FOLDER": tmp_path, **overrides}
    cfg = type("Cfg", (TestConfig,), attrs)
    return create_app(cfg)


@pytest.fixture
def limited_app(tmp_path):
    app = _make_app(tmp_path, RATELIMIT_ENABLED=True, RATELIMIT_ANON_PER_MINUTE=5,
                    RATELIMIT_USER_PER_MINUTE=8)
    with app.app_context():
        yield app
        db.drop_all()


def test_anonymous_flood_gets_429(limited_app):
    client = limited_app.test_client()
    codes = [client.get("/").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5
    assert codes[5] == 429
    response = client.get("/")
    assert int(response.headers["Retry-After"]) > 0
    assert "Слишком много запросов" in response.get_data(as_text=True)


def test_static_files_not_limited(limited_app):
    client = limited_app.test_client()
    for _ in range(10):
        assert client.get("/static/css/style.css").status_code == 200


def test_limits_are_per_ip(limited_app):
    client = limited_app.test_client()
    for _ in range(5):
        client.get("/", environ_base={"REMOTE_ADDR": "10.0.0.1"})
    assert client.get("/", environ_base={"REMOTE_ADDR": "10.0.0.1"}).status_code == 429
    assert client.get("/", environ_base={"REMOTE_ADDR": "10.0.0.2"}).status_code == 200


def test_spoofed_forwarded_for_does_not_bypass_limit(limited_app):
    client = limited_app.test_client()
    codes = [
        client.get("/", headers={"X-Forwarded-For": f"1.2.3.{i}"}).status_code for i in range(7)
    ]
    assert 429 in codes


def test_logged_in_users_from_same_ip_have_separate_limits(tmp_path):
    # Без общего app_context: иначе Flask-Login кэширует пользователя в g между запросами
    app = _make_app(tmp_path, RATELIMIT_ENABLED=True, RATELIMIT_USER_PER_MINUTE=8)
    first, second = app.test_client(), app.test_client()
    for client, name in ((first, "Один"), (second, "Два")):
        assert client.post("/login", data={"surname": "Иванов", "first_name": name,
                                          "school_class": "9А"}).status_code == 302
    for _ in range(8):
        first.get("/student/")
    assert first.get("/student/").status_code == 429
    assert second.get("/student/").status_code == 200
    with app.app_context():
        db.drop_all()


def test_rate_limited_autosave_returns_json(limited_app):
    client = limited_app.test_client()
    for _ in range(5):
        client.get("/")
    response = client.post("/student/attempt/1/save", json={"answers": {}})
    assert response.status_code == 429
    assert response.get_json()["ok"] is False


def test_security_headers(client):
    response = client.get("/")
    csp = response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in csp
    assert "script-src 'self';" in csp
    assert "https://" not in csp  # никаких сторонних (зарубежных) доменов
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "Strict-Transport-Security" not in response.headers  # только по HTTPS
    https = client.get("/", base_url="https://localhost")
    assert "max-age" in https.headers["Strict-Transport-Security"]


def test_private_pages_not_cached(client, student):
    use_student_session(client, "vasya")
    assert client.get("/student/").headers["Cache-Control"] == "no-store"
    assert "no-store" not in client.get("/").headers.get("Cache-Control", "")


def test_no_inline_scripts_in_templates():
    """CSP запрещает встроенные скрипты — в шаблонах их быть не должно."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    for path in root.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", text), path.name
        assert not re.search(r"\son(click|change|submit|load|input)=", text), path.name


def test_pages_load_nothing_from_other_domains(client, student):
    """Шрифты и KaTeX — с нашего сервера: IP учеников не уходит сторонним сервисам."""
    import re

    use_student_session(client, "vasya")
    for url in ("/", "/login", "/student/"):
        page = client.get(url).get_data(as_text=True)
        assert not re.search(r'(src|href)="https?://', page), url
    for asset in ("vendor/katex/katex.min.js", "vendor/katex/contrib/auto-render.min.js",
                  "vendor/katex/katex.min.css", "vendor/manrope/fonts.css"):
        assert client.get(f"/static/{asset}").status_code == 200, asset


def test_robots_txt_hides_private_sections(client):
    text = client.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /teacher/" in text


def test_refuses_to_start_without_secret_key(tmp_path):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        _make_app(tmp_path, TESTING=False, SECRET_KEY=DEV_SECRET_KEY)


def test_trusted_proxy_uses_forwarded_ip(tmp_path):
    app = _make_app(tmp_path, TRUSTED_PROXIES=1, RATELIMIT_ENABLED=True, RATELIMIT_ANON_PER_MINUTE=2)
    with app.app_context():
        client = app.test_client()
        for _ in range(2):
            client.get("/", headers={"X-Forwarded-For": "5.5.5.5"})
        assert client.get("/", headers={"X-Forwarded-For": "5.5.5.5"}).status_code == 429
        assert client.get("/", headers={"X-Forwarded-For": "6.6.6.6"}).status_code == 200
        db.drop_all()


def test_backup_command(tmp_path):
    db_file = tmp_path / "site.db"
    app = _make_app(tmp_path, SQLALCHEMY_DATABASE_URI=f"sqlite:///{db_file}", BACKUPS_TO_KEEP=2)
    app.instance_path = str(tmp_path / "instance")
    runner = app.test_cli_runner()
    for _ in range(3):
        result = runner.invoke(args=["backup-db"])
        assert "Резервная копия сохранена" in result.output
    # Имена копий различаются секундами; хранится не больше BACKUPS_TO_KEEP
    assert 1 <= len(list((tmp_path / "instance" / "backups").glob("app-*.db"))) <= 2
