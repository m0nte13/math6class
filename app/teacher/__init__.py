from flask import Blueprint

from ..security import require_role

bp = Blueprint("teacher", __name__, url_prefix="/teacher")


@bp.before_request
def _only_teachers():
    """Проверка прав на каждом маршруте кабинета учителя."""
    return require_role("teacher")


from . import routes_people, routes_results, routes_tests  # noqa: E402,F401
