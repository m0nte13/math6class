from flask import Response

from ..auth.routes import login
from . import bp

# Поисковики индексируют только публичную главную страницу
ROBOTS_TXT = """User-agent: *
Disallow: /teacher/
Disallow: /student/
Disallow: /login
"""


@bp.route("/", methods=["GET", "POST"])
def index():
    return login()


@bp.route("/robots.txt")
def robots():
    return Response(ROBOTS_TXT, mimetype="text/plain")
