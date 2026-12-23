"""Кабинет ученика: тесты, прохождение, результаты, история."""
from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import update

from ..extensions import db
from ..grading import is_answered
from ..models import Attempt, Test
from ..services import (
    AttemptError,
    active_attempt,
    attempts_left,
    attempts_used,
    can_view_test,
    check_can_start,
    expire_if_needed,
    remaining_seconds,
    save_answers,
    start_attempt,
    student_attempts,
    submit_attempt,
    visible_tests_for,
)
from ..utils import utcnow
from . import bp


def _browser_token():
    if current_user.is_student_session:
        return session.get("student_browser") or current_user.get_id().partition(":")[2]
    return None


def _own_attempt(attempt_id):
    """Ученик может открыть только свою попытку; чужая выглядит как несуществующая."""
    attempt = student_attempts(current_user, _browser_token()).filter_by(id=attempt_id).first()
    if attempt is None:
        abort(404)
    return attempt


def _close_my_overdue():
    for attempt in student_attempts(current_user, _browser_token()).filter_by(status=Attempt.STATUS_IN_PROGRESS):
        expire_if_needed(attempt)


@bp.route("/")
def dashboard():
    _close_my_overdue()
    token = _browser_token()
    own = student_attempts(current_user, token)
    cards = []
    for test in visible_tests_for(current_user):
        finished = own.filter(Attempt.test_id == test.id, Attempt.status != Attempt.STATUS_IN_PROGRESS)
        best = max(finished, key=lambda a: a.percent, default=None)
        cards.append({
            "test": test,
            "used": attempts_used(current_user, test, token),
            "left": attempts_left(current_user, test, token),
            "active": active_attempt(current_user, test, browser_token=token),
            "best": best,
        })
    recent = (
        own.filter(Attempt.status != Attempt.STATUS_IN_PROGRESS)
        .order_by(Attempt.started_at.desc())
        .limit(5)
        .all()
    )
    return render_template("student/dashboard.html", cards=cards, recent=recent)


@bp.route("/history")
def history():
    _close_my_overdue()
    attempts = (
        student_attempts(current_user, _browser_token()).order_by(Attempt.started_at.desc()).all()
    )
    finished = [a for a in attempts if a.is_finished]
    avg = round(sum(a.percent for a in finished) / len(finished), 1) if finished else None
    return render_template("student/history.html", attempts=attempts, avg=avg)


@bp.route("/test/<int:test_id>")
def test_intro(test_id):
    test = db.session.get(Test, test_id)
    if test is None or not can_view_test(current_user, test):
        abort(404)
    token = _browser_token()
    return render_template(
        "student/test_intro.html",
        test=test,
        active=active_attempt(current_user, test, browser_token=token),
        used=attempts_used(current_user, test, token),
        left=attempts_left(current_user, test, token),
        reason=check_can_start(current_user, test, browser_token=token),
    )


@bp.route("/test/<int:test_id>/start", methods=["POST"])
def start(test_id):
    test = db.session.get(Test, test_id)
    if test is None or not test.is_assigned_to(current_user) or not test.is_published:
        abort(404)
    try:
        attempt = start_attempt(current_user, test, browser_token=_browser_token())
    except AttemptError as error:
        flash(str(error), "warning")
        return redirect(url_for("student.dashboard"))
    return redirect(url_for("student.take", attempt_id=attempt.id))


@bp.route("/attempt/<int:attempt_id>")
def take(attempt_id):
    attempt = _own_attempt(attempt_id)
    expire_if_needed(attempt)
    if attempt.is_finished:
        return redirect(url_for("student.result", attempt_id=attempt.id))
    saved = {qid: a.get_value() for qid, a in attempt.answers_by_question().items()}
    # В шаблон уходят только тексты вопросов и вариантов, без признаков правильности
    items = []
    for question in attempt.ordered_questions():
        value = saved.get(question.id)
        items.append({
            "question": question,
            "options": attempt.ordered_options(question),
            "value": value,
            "answered": is_answered(question, value),
        })
    return render_template(
        "student/take_test.html",
        attempt=attempt,
        test=attempt.test,
        items=items,
        remaining=remaining_seconds(attempt),
    )


@bp.route("/attempt/<int:attempt_id>/save", methods=["POST"])
def save(attempt_id):
    attempt = _own_attempt(attempt_id)
    payload = request.get_json(silent=True) or {}
    try:
        save_answers(attempt, payload.get("answers", {}))
    except AttemptError as error:
        return jsonify(
            ok=False,
            error=str(error),
            finished=attempt.is_finished,
            redirect=url_for("student.result", attempt_id=attempt.id),
        ), 409
    return jsonify(ok=True, remaining=remaining_seconds(attempt), saved_at=utcnow().isoformat())


@bp.route("/attempt/<int:attempt_id>/event", methods=["POST"])
def event(attempt_id):
    """Ученик ушёл со вкладки во время теста (visibilitychange)."""
    attempt = _own_attempt(attempt_id)
    payload = request.get_json(silent=True) or {}
    if (isinstance(payload, dict) and payload.get("type") == "hidden"
            and attempt.status == Attempt.STATUS_IN_PROGRESS and not expire_if_needed(attempt)):
        db.session.execute(
            update(Attempt)
            .where(Attempt.id == attempt.id, Attempt.status == Attempt.STATUS_IN_PROGRESS)
            .values(tab_switches=Attempt.tab_switches + 1)
        )
        db.session.commit()
    return jsonify(ok=True, tab_switches=attempt.tab_switches)


@bp.route("/attempt/<int:attempt_id>/submit", methods=["POST"])
def submit(attempt_id):
    attempt = _own_attempt(attempt_id)
    if attempt.is_finished:
        return redirect(url_for("student.result", attempt_id=attempt.id))
    # Форма теста перечисляет свои вопросы в qids: так пустой ответ (снятая галочка)
    # отличается от вопроса, которого в запросе нет. Отсутствующие не трогаем —
    # для них остаётся автосохранённый ответ.
    listed = set(request.form.getlist("qids"))
    raw = {}
    for question in attempt.test.questions:
        key = f"q_{question.id}"
        if str(question.id) not in listed and key not in request.form:
            continue
        if question.type == "multiple":
            raw[question.id] = request.form.getlist(key)
        else:
            raw[question.id] = request.form.get(key)
    try:
        submit_attempt(attempt, raw)
    except AttemptError as error:
        flash(str(error), "warning")
    if attempt.status == Attempt.STATUS_EXPIRED:
        flash("Время вышло — тест сдан автоматически с сохранёнными ответами.", "info")
    else:
        flash("Тест сдан!", "success")
    return redirect(url_for("student.result", attempt_id=attempt.id))


@bp.route("/attempt/<int:attempt_id>/result")
def result(attempt_id):
    attempt = _own_attempt(attempt_id)
    expire_if_needed(attempt)
    if not attempt.is_finished:
        return redirect(url_for("student.take", attempt_id=attempt.id))
    review = None
    if attempt.test.show_answers:
        answers = attempt.answers_by_question()
        review = []
        for question in attempt.ordered_questions():
            answer = answers.get(question.id)
            review.append({
                "question": question,
                "value": answer.get_value() if answer else None,
                "correct": bool(answer and answer.is_correct),
                "points": answer.points_awarded if answer else 0,
            })
    return render_template("student/result.html", attempt=attempt, test=attempt.test, review=review)
