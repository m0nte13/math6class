from flask import Blueprint

from ..security import require_role

bp = Blueprint("student", __name__, url_prefix="/student")


@bp.before_request
def _only_students():
    """Каждый маршрут кабинета ученика доступен только ученику."""
    return require_role("student")


from . import routes  # noqa: E402,F401
