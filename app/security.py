"""Права доступа и защита входа."""
import time
from collections import deque
from functools import wraps
from threading import Lock
from urllib.parse import urlsplit

from flask import abort, current_app
from flask_login import current_user

from .extensions import login_manager
from .models import User


def require_role(role):
    """Проверка роли для before_request целого blueprint."""
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != role:
        abort(403)
    return None


def teacher_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        denied = require_role("teacher")
        if denied is not None:
            return denied
        return view(*args, **kwargs)

    return wrapper


class LoginFailures:
    """Неудачные входы за последние минуты.

    Хранятся только в памяти процесса и забываются через LOGIN_WINDOW_MINUTES:
    IP-адреса в базу не записываются (152-ФЗ), а защита от подбора пароля работает.
    """

    def __init__(self):
        self._events = deque()  # (время, ip, ключ никнейма)
        self._lock = Lock()

    def _prune(self, window):
        border = time.monotonic() - window
        while self._events and self._events[0][0] < border:
            self._events.popleft()

    def add(self, nickname, ip, window):
        with self._lock:
            self._prune(window)
            self._events.append((time.monotonic(), ip, User.make_key(nickname)))

    def count(self, nickname, ip, window):
        """(неудач с этого IP, неудач с этого IP для этого никнейма)."""
        key = User.make_key(nickname)
        with self._lock:
            self._prune(window)
            by_ip = [e for e in self._events if e[1] == ip]
        return len(by_ip), sum(1 for e in by_ip if e[2] == key)


def _failures():
    return current_app.extensions.setdefault("login_failures", LoginFailures())


def _window():
    return current_app.config["LOGIN_WINDOW_MINUTES"] * 60


def record_login_failure(nickname, ip):
    _failures().add(nickname, ip, _window())


def is_login_blocked(nickname, ip):
    """Слишком много неудачных входов за последние минуты?"""
    cfg = current_app.config
    by_ip, same_nick = _failures().count(nickname, ip, _window())
    return by_ip >= cfg["LOGIN_MAX_FAILURES_PER_IP"] or same_nick >= cfg["LOGIN_MAX_FAILURES"]


def is_safe_next(target):
    """Разрешаем редирект только на относительные адреса нашего сайта."""
    if not target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//")
