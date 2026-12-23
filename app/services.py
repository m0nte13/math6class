"""Логика попыток: доступность тестов, старт, автосохранение, сдача, таймер.

Время теста контролирует сервер: при старте попытки записывается deadline_at,
и любые ответы после него (с небольшим запасом на сеть) не принимаются.
"""
import json
import random
from datetime import timedelta

from flask import current_app
from sqlalchemy import update

from .extensions import db
from .grading import coerce_answer, grade_question
from .models import Answer, Attempt, AttemptBrowser, Test, TestIdentityLimit
from .utils import utcnow


class AttemptError(Exception):
    """Действие с попыткой невозможно; текст исключения показывается ученику."""


def _grace():
    return timedelta(seconds=current_app.config["TIME_GRACE_SECONDS"])


def visible_tests_for(user, now=None):
    """Тесты, которые ученик видит прямо сейчас: опубликованы, назначены ему и открыты."""
    now = now or utcnow()
    tests = Test.query.filter_by(is_published=True).order_by(Test.created_at.desc()).all()
    return [t for t in tests if t.is_assigned_to(user) and t.is_open(now)]


def can_view_test(user, test, now=None):
    return test.is_published and test.is_assigned_to(user) and test.is_open(now)


def student_attempts(user, browser_token=None):
    query = Attempt.query.filter_by(user_id=user.id)
    if browser_token is not None:
        query = query.filter(Attempt.browser.has(token=browser_token))
    return query


def attempts_used(user, test, browser_token=None):
    if db.session.get(TestIdentityLimit, test.id):
        browser_token = None
    return student_attempts(user, browser_token).filter_by(test_id=test.id).count()


def attempts_left(user, test, browser_token=None):
    """None — без ограничения."""
    if not test.max_attempts:
        return None
    return max(0, test.max_attempts - attempts_used(user, test, browser_token))


def is_overdue(attempt, now=None):
    now = now or utcnow()
    return attempt.deadline_at is not None and now > attempt.deadline_at + _grace()


def remaining_seconds(attempt, now=None):
    if attempt.deadline_at is None:
        return None
    now = now or utcnow()
    return max(0, int((attempt.deadline_at - now).total_seconds()))


def expire_if_needed(attempt, now=None):
    """Закрывает просроченную попытку. Возвращает True, если попытка была закрыта."""
    if attempt.status == Attempt.STATUS_IN_PROGRESS and is_overdue(attempt, now):
        finalize_attempt(attempt, status=Attempt.STATUS_EXPIRED, now=now)
        return True
    return False


def close_expired_attempts(now=None):
    """Закрывает все просроченные попытки (например, ученик закрыл браузер)."""
    now = now or utcnow()
    overdue = Attempt.query.filter(
        Attempt.status == Attempt.STATUS_IN_PROGRESS,
        Attempt.deadline_at.isnot(None),
        Attempt.deadline_at < now - _grace(),
    ).all()
    for attempt in overdue:
        finalize_attempt(attempt, status=Attempt.STATUS_EXPIRED, now=now)
    return len(overdue)


def active_attempt(user, test, now=None, *, browser_token=None):
    attempt = student_attempts(user, browser_token).filter_by(
        test_id=test.id, status=Attempt.STATUS_IN_PROGRESS
    ).first()
    if attempt and expire_if_needed(attempt, now):
        return None
    return attempt


def check_can_start(user, test, now=None, *, browser_token=None):
    """Возвращает текст причины, если начать новую попытку нельзя, иначе None."""
    now = now or utcnow()
    if not test.is_published or not test.is_assigned_to(user):
        return "Этот тест вам недоступен."
    if not test.is_open(now):
        return "Тест сейчас закрыт."
    if not test.questions:
        return "В тесте пока нет вопросов."
    if test.max_attempts and attempts_used(user, test, browser_token) >= test.max_attempts:
        return "Попытки для этого теста закончились."
    return None


def start_attempt(user, test, now=None, *, browser_token=None):
    """Продолжает незавершённую попытку или начинает новую."""
    now = now or utcnow()
    existing = active_attempt(user, test, now, browser_token=browser_token)
    if existing:
        return existing
    locked = user.is_student_session and db.session.get(TestIdentityLimit, test.id) is not None
    if locked:
        # Сериализуем проверку лимита и запись попытки для этого теста.
        db.session.execute(
            update(TestIdentityLimit)
            .where(TestIdentityLimit.test_id == test.id)
            .values(test_id=test.id)
        )
    reason = check_can_start(user, test, now, browser_token=browser_token)
    if reason:
        if locked:
            db.session.rollback()
        raise AttemptError(reason)

    questions = list(test.questions)
    if test.shuffle_questions:
        random.shuffle(questions)
    option_order = {}
    for question in questions:
        ids = [o.id for o in question.options]
        if test.shuffle_options:
            random.shuffle(ids)
        option_order[str(question.id)] = ids

    deadline = None
    if test.time_limit:
        deadline = now + timedelta(minutes=test.time_limit)
    if test.closes_at:
        deadline = min(deadline, test.closes_at) if deadline else test.closes_at

    attempt = Attempt(
        user=user,
        test=test,
        started_at=now,
        deadline_at=deadline,
        max_score=test.max_score,
        question_order=json.dumps([q.id for q in questions]),
        option_order=json.dumps(option_order),
    )
    if browser_token is not None:
        attempt.browser = AttemptBrowser(token=browser_token)
    db.session.add(attempt)
    db.session.commit()
    return attempt


def save_answers(attempt, raw_answers, now=None):
    """Автосохранение. raw_answers: {id вопроса: значение}. Чужие вопросы игнорируются."""
    now = now or utcnow()
    if attempt.status != Attempt.STATUS_IN_PROGRESS:
        raise AttemptError("Попытка уже завершена.")
    if is_overdue(attempt, now):
        finalize_attempt(attempt, status=Attempt.STATUS_EXPIRED, now=now)
        raise AttemptError("Время на выполнение теста истекло.")
    if not isinstance(raw_answers, dict):
        raise AttemptError("Неверный формат ответов.")

    questions = {q.id: q for q in attempt.test.questions}
    existing = attempt.answers_by_question()
    for key, raw in raw_answers.items():
        try:
            question_id = int(key)
        except (TypeError, ValueError):
            continue
        question = questions.get(question_id)
        if question is None:
            continue
        answer = existing.get(question_id)
        if answer is None:
            answer = Answer(attempt=attempt, question_id=question_id)
            db.session.add(answer)
            existing[question_id] = answer
        answer.set_value(coerce_answer(question, raw))
    db.session.commit()


def finalize_attempt(attempt, status=Attempt.STATUS_FINISHED, now=None):
    """Проверяет все ответы и закрывает попытку."""
    now = now or utcnow()
    answers = attempt.answers_by_question()
    score = 0.0
    max_score = 0.0
    for question in attempt.test.questions:
        max_score += question.points
        answer = answers.get(question.id)
        if answer is None:
            continue
        ok, points = grade_question(question, answer.get_value())
        answer.is_correct = ok
        answer.points_awarded = points
        score += points
    attempt.score = score
    attempt.max_score = max_score
    attempt.status = status
    finished = now
    if attempt.deadline_at and finished > attempt.deadline_at:
        finished = attempt.deadline_at
    attempt.finished_at = finished
    db.session.commit()
    return attempt


def submit_attempt(attempt, raw_answers=None, now=None):
    """Сдача теста учеником. Если время вышло, учитываются только автосохранённые ответы."""
    now = now or utcnow()
    if attempt.status != Attempt.STATUS_IN_PROGRESS:
        return attempt
    if is_overdue(attempt, now):
        return finalize_attempt(attempt, status=Attempt.STATUS_EXPIRED, now=now)
    if raw_answers:
        save_answers(attempt, raw_answers, now)
    return finalize_attempt(attempt, status=Attempt.STATUS_FINISHED, now=now)
