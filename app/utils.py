"""Вспомогательные функции: время, классы, оценки, форматирование."""
import re
import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import current_app

# Латинские буквы, похожие на кириллические: «9A» превращается в «9А»
_LATIN_TO_CYR = str.maketrans("ABEKMHOPCTX", "АВЕКМНОРСТХ")


def utcnow():
    """Текущее время в UTC без tzinfo (так время хранится в базе)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _tz():
    return ZoneInfo(current_app.config["APP_TIMEZONE"])


def to_local(dt):
    """UTC из базы → локальное время учителя."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(_tz()).replace(tzinfo=None)


def local_to_utc(dt):
    """Локальное время из формы → UTC для базы."""
    if dt is None:
        return None
    return dt.replace(tzinfo=_tz()).astimezone(timezone.utc).replace(tzinfo=None)


def format_dt(dt, fmt="%d.%m.%Y %H:%M"):
    if dt is None:
        return "—"
    return to_local(dt).strftime(fmt)


def format_duration(seconds):
    if seconds is None:
        return "—"
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} ч {minutes:02d} мин"
    return f"{minutes} мин {secs:02d} с"


def format_number(value):
    """2.0 → «2», 0.225 → «0,225»."""
    if value is None:
        return "—"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def normalize_class(value):
    """« 9 а » → «9А», «11-b» → «11В»."""
    if not value:
        return ""
    value = re.sub(r"[\s\-]", "", value).upper().replace("Ё", "Е")
    return value.translate(_LATIN_TO_CYR)


def class_matches(target, student_class):
    """Тест для «9» доступен всей параллели (9А, 9Б…), для «9А» только 9А."""
    target = normalize_class(target)
    student = normalize_class(student_class)
    if not target or not student:
        return False
    if target == student:
        return True
    if target.isdigit():
        match = re.match(r"^(\d+)", student)
        return bool(match) and match.group(1) == target
    return False


def grade_for(percent):
    for threshold, grade in current_app.config["GRADE_THRESHOLDS"]:
        if percent >= threshold:
            return grade
    return 2


def generate_password(length=8):
    """Читаемый временный пароль без похожих символов (0/O, 1/l)."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def client_ip(request):
    """IP клиента.

    Заголовок X-Forwarded-For напрямую не читаем: его может подставить кто угодно
    и обойти ограничение попыток входа. За прокси (PythonAnywhere, Render) реальный
    адрес подставляет ProxyFix, если задан TRUSTED_PROXIES.
    """
    return (request.remote_addr or "")[:45]
