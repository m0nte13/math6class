"""Ограничение частоты запросов: защита от флуда, перебора и простых DoS-атак.

Счётчики хранятся в памяти процесса — этого достаточно для одного сервера
(PythonAnywhere, Render). От настоящей распределённой DDoS-атаки приложение
само себя не защитит: для этого нужна защита на уровне хостинга (российский
провайдер, DDoS-Guard), см. раздел «Защита сайта» в README.
"""
import threading
import time
from collections import deque

from flask import abort, g, request
from flask_login import current_user

# Счётчики, к которым давно не обращались, удаляются (самое длинное окно — час)
_MAX_WINDOW = 3600


class RateLimiter:
    """Скользящее окно: не больше limit запросов за window секунд на ключ."""

    def __init__(self):
        self._hits = {}
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    def hit(self, key, limit, window):
        """Учитывает запрос. Возвращает 0, если он разрешён, иначе сколько секунд ждать."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_cleanup > 60:
                self._cleanup(now)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return int(hits[0] + window - now) + 1
            hits.append(now)
            return 0

    def _cleanup(self, now):
        stale = [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - _MAX_WINDOW]
        for key in stale:
            del self._hits[key]
        self._last_cleanup = now


def init_rate_limits(app):
    limiter = RateLimiter()
    app.extensions["rate_limiter"] = limiter

    @app.before_request
    def _check_rate_limits():
        cfg = app.config
        if not cfg["RATELIMIT_ENABLED"] or request.endpoint == "static":
            return None
        ip = request.remote_addr or "unknown"
        # Вошедших считаем по аккаунту, а не по IP: в школе весь класс
        # выходит в интернет с одного адреса и не должен мешать друг другу.
        rules = [(f"ip:{ip}", cfg["RATELIMIT_IP_PER_MINUTE"], 60)]
        if current_user.is_authenticated:
            rules.append((f"user:{current_user.id}", cfg["RATELIMIT_USER_PER_MINUTE"], 60))
        else:
            rules.append((f"anon:{ip}", cfg["RATELIMIT_ANON_PER_MINUTE"], 60))
        for key, limit, window in rules:
            wait = limiter.hit(key, limit, window)
            if wait:
                g.retry_after = wait
                abort(429)
        return None
