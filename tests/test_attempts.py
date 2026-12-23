"""Попытки: подсчёт баллов, ограничение числа попыток, серверный таймер, даты доступа."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Attempt, Group, StudentIdentity, User
from app.services import (
    AttemptError,
    check_can_start,
    close_expired_attempts,
    finalize_attempt,
    remaining_seconds,
    save_answers,
    start_attempt,
    submit_attempt,
    visible_tests_for,
)
from app.utils import utcnow
from app.student_profiles import merge_previous_student_sessions

from .conftest import correct_answers


def test_full_score_for_correct_answers(student, quiz):
    attempt = start_attempt(student, quiz)
    submit_attempt(attempt, correct_answers(quiz))
    assert attempt.status == Attempt.STATUS_FINISHED
    assert attempt.score == 5
    assert attempt.max_score == 5
    assert attempt.percent == 100


def test_partial_score(student, quiz):
    answers = correct_answers(quiz)
    numeric = next(q for q in quiz.questions if q.type == "numeric")
    answers[numeric.id] = "10.5"  # вне погрешности
    attempt = start_attempt(student, quiz)
    submit_attempt(attempt, answers)
    assert attempt.score == 4
    assert attempt.percent == 80


def test_unanswered_attempt_scores_zero(student, quiz):
    attempt = start_attempt(student, quiz)
    submit_attempt(attempt, {})
    assert attempt.score == 0
    assert attempt.max_score == 5


def test_start_returns_existing_active_attempt(student, quiz):
    first = start_attempt(student, quiz)
    second = start_attempt(student, quiz)
    assert first.id == second.id
    assert Attempt.query.count() == 1


def test_merge_previous_sessions_preserves_results_and_groups(quiz):
    first = User.for_student_session("Семёнов Пётр", "9А")
    second = User.for_student_session("семенов петр", "9-А")
    group = Group(name="Математика")
    second.groups.append(group)
    db.session.add_all([first, second])
    db.session.commit()
    first_attempt = start_attempt(first, quiz)
    second_attempt = start_attempt(second, quiz)
    submit_attempt(second_attempt, correct_answers(quiz))
    second_token = second.get_id().partition(":")[2]

    merge_previous_student_sessions()
    merge_previous_student_sessions()

    assert User.query.count() == 1
    assert StudentIdentity.query.one().user == first
    assert first.groups == [group]
    assert first_attempt.user == first
    assert second_attempt.user == first
    assert second_attempt.score == 5
    assert second_attempt.browser.token == second_token


def test_attempt_limit(student, quiz):
    for _ in range(quiz.max_attempts):
        submit_attempt(start_attempt(student, quiz), {})
    assert check_can_start(student, quiz) == "Попытки для этого теста закончились."
    with pytest.raises(AttemptError):
        start_attempt(student, quiz)


def test_unlimited_attempts(student, quiz):
    quiz.max_attempts = 0
    db.session.commit()
    for _ in range(5):
        submit_attempt(start_attempt(student, quiz), {})
    assert check_can_start(student, quiz) is None


def test_deadline_set_by_server(student, quiz):
    quiz.time_limit = 10
    db.session.commit()
    now = utcnow()
    attempt = start_attempt(student, quiz, now=now)
    assert attempt.deadline_at == now + timedelta(minutes=10)
    assert remaining_seconds(attempt, now) == 600


def test_deadline_capped_by_close_date(student, quiz):
    now = utcnow()
    quiz.time_limit = 60
    quiz.closes_at = now + timedelta(minutes=5)
    db.session.commit()
    attempt = start_attempt(student, quiz, now=now)
    assert attempt.deadline_at == quiz.closes_at


def test_save_after_deadline_is_rejected_and_attempt_expires(student, quiz):
    quiz.time_limit = 5
    db.session.commit()
    now = utcnow()
    attempt = start_attempt(student, quiz, now=now)
    later = now + timedelta(minutes=6)
    with pytest.raises(AttemptError):
        save_answers(attempt, correct_answers(quiz), now=later)
    assert attempt.status == Attempt.STATUS_EXPIRED
    assert attempt.score == 0
    assert attempt.finished_at == attempt.deadline_at


def test_save_within_grace_period_is_accepted(app, student, quiz):
    quiz.time_limit = 5
    db.session.commit()
    now = utcnow()
    attempt = start_attempt(student, quiz, now=now)
    grace = app.config["TIME_GRACE_SECONDS"]
    save_answers(attempt, correct_answers(quiz), now=attempt.deadline_at + timedelta(seconds=grace - 1))
    assert attempt.status == Attempt.STATUS_IN_PROGRESS


def test_late_submit_counts_only_autosaved_answers(student, quiz):
    quiz.time_limit = 5
    db.session.commit()
    now = utcnow()
    attempt = start_attempt(student, quiz, now=now)
    answers = correct_answers(quiz)
    single = next(q for q in quiz.questions if q.type == "single")
    # Вовремя автосохранён только один ответ
    save_answers(attempt, {single.id: answers[single.id]}, now=now + timedelta(minutes=1))
    # Попытка прислать все ответы после дедлайна
    submit_attempt(attempt, answers, now=now + timedelta(minutes=30))
    assert attempt.status == Attempt.STATUS_EXPIRED
    assert attempt.score == 1


def test_close_expired_attempts(student, quiz):
    quiz.time_limit = 1
    db.session.commit()
    now = utcnow()
    attempt = start_attempt(student, quiz, now=now)
    assert close_expired_attempts(now=now + timedelta(minutes=5)) == 1
    assert attempt.status == Attempt.STATUS_EXPIRED


def test_cannot_save_to_finished_attempt(student, quiz):
    attempt = start_attempt(student, quiz)
    finalize_attempt(attempt)
    with pytest.raises(AttemptError):
        save_answers(attempt, correct_answers(quiz))


def test_answers_to_foreign_questions_are_ignored(student, quiz):
    attempt = start_attempt(student, quiz)
    save_answers(attempt, {"99999": "1", "мусор": "2"})
    assert attempt.answers == []


def test_test_visibility_by_dates_and_class(student, other_student, quiz):
    now = utcnow()
    assert quiz in visible_tests_for(student, now)
    assert quiz not in visible_tests_for(other_student, now)  # 10Б, а тест для 9 классов

    quiz.opens_at = now + timedelta(hours=1)
    db.session.commit()
    assert quiz not in visible_tests_for(student, now)
    assert check_can_start(student, quiz, now) == "Тест сейчас закрыт."

    quiz.opens_at = None
    quiz.closes_at = now - timedelta(minutes=1)
    db.session.commit()
    assert quiz not in visible_tests_for(student, now)


def test_unpublished_test_hidden(student, quiz):
    quiz.is_published = False
    db.session.commit()
    assert quiz not in visible_tests_for(student)
    with pytest.raises(AttemptError):
        start_attempt(student, quiz)


def test_shuffle_keeps_all_questions(student, quiz):
    quiz.shuffle_questions = True
    quiz.shuffle_options = True
    db.session.commit()
    attempt = start_attempt(student, quiz)
    assert sorted(q.id for q in attempt.ordered_questions()) == sorted(q.id for q in quiz.questions)
    for q in quiz.questions:
        assert sorted(o.id for o in attempt.ordered_options(q)) == sorted(o.id for o in q.options)
