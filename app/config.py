"""Настройки приложения. Секреты берутся из переменных окружения (.env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEV_SECRET_KEY = "dev-insecure-key-change-me"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or DEV_SECRET_KEY
    TEACHER_NICKNAME = os.environ.get("TEACHER_NICKNAME", "").strip()
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or (
        "sqlite:///" + str(BASE_DIR / "instance" / "app.db")
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Часовой пояс, в котором учитель видит и вводит даты
    APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Europe/Moscow")

    # Загрузка картинок к вопросам
    UPLOAD_FOLDER = BASE_DIR / "app" / "static" / "uploads"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 МБ

    # CSRF-токен действует всю сессию (тест может идти дольше часа)
    WTF_CSRF_TIME_LIMIT = None

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    # Ограничение попыток входа: не более N неудач за окно (по паре никнейм + IP)
    LOGIN_MAX_FAILURES = 5
    # Общий предел неудач с одного IP (в школе весь класс может сидеть за одним IP)
    LOGIN_MAX_FAILURES_PER_IP = 30
    LOGIN_WINDOW_MINUTES = 10
    # Журнал входов (IP, браузер) — персональные данные: старые записи удаляются
    LOGIN_LOG_RETENTION_DAYS = 180

    # Запас по времени на задержки сети при сдаче теста, секунд
    TIME_GRACE_SECONDS = 10

    # Перевод процента в оценку: (минимальный процент, оценка)
    GRADE_THRESHOLDS = [(85, 5), (65, 4), (45, 3)]

    RESULTS_PER_PAGE = 50

    # Сколько прокси стоит перед приложением (PythonAnywhere, Render — 1).
    # Только тогда доверяем заголовку X-Forwarded-For, иначе IP можно подделать.
    TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "0"))

    # Ограничение частоты запросов (в минуту / в час)
    RATELIMIT_ENABLED = os.environ.get("RATELIMIT_ENABLED", "1") == "1"
    RATELIMIT_IP_PER_MINUTE = 1500       # общий потолок на один IP (целый класс за NAT)
    RATELIMIT_ANON_PER_MINUTE = 120      # гость: главная и вход
    RATELIMIT_USER_PER_MINUTE = 240      # вошедший ученик или учитель

    # Сколько резервных копий базы хранить (flask backup-db)
    BACKUPS_TO_KEEP = 30


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False  # включается в отдельных тестах
