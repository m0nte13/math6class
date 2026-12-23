"""Проверка ответов всех типов. Без базы данных: вопросы — простые объекты."""
from types import SimpleNamespace as NS

import pytest

from app.grading import (
    check_multiple,
    check_numeric,
    check_single,
    check_text,
    coerce_answer,
    grade_question,
    normalize_text,
    parse_number,
)


def make_question(type_, options=(), points=1, **kwargs):
    opts = [NS(id=i, text=f"вариант {i}", is_correct=ok) for i, ok in options]
    fields = dict(type=type_, options=opts, points=points, numeric_answer=None,
                  tolerance=0, tolerance_type="abs", text_answers="")
    fields.update(kwargs)
    q = NS(**fields)
    q.get_text_answers = lambda: [s.strip() for s in (q.text_answers or "").splitlines() if s.strip()]
    return q


# ---------- Один вариант ----------

def test_single_correct_and_wrong():
    q = make_question("single", [(1, False), (2, True), (3, False)], points=2)
    assert grade_question(q, 2) == (True, 2)
    assert grade_question(q, 1) == (False, 0)
    assert grade_question(q, None) == (False, 0)


def test_single_rejects_foreign_option_id():
    q = make_question("single", [(1, False), (2, True)])
    assert coerce_answer(q, "999") is None
    assert coerce_answer(q, "abc") is None
    assert coerce_answer(q, ["2"]) == 2


def test_check_single_requires_exactly_one_correct():
    assert check_single(5, [5])
    assert not check_single(5, [5, 6])


# ---------- Несколько вариантов ----------

def test_multiple_needs_exact_set():
    q = make_question("multiple", [(1, True), (2, False), (3, True)], points=3)
    assert grade_question(q, [1, 3]) == (True, 3)
    assert grade_question(q, [3, 1]) == (True, 3)
    assert grade_question(q, [1]) == (False, 0)          # неполный набор
    assert grade_question(q, [1, 2, 3]) == (False, 0)    # лишний вариант
    assert grade_question(q, []) == (False, 0)


def test_multiple_coerce_filters_and_deduplicates():
    q = make_question("multiple", [(1, True), (2, False)])
    assert coerce_answer(q, ["2", "1", "1", "x", "77"]) == [1, 2]
    assert coerce_answer(q, None) == []


def test_check_multiple_empty_correct_never_matches():
    assert not check_multiple([], [])


# ---------- Числовой ответ ----------

@pytest.mark.parametrize("raw, expected", [
    ("9.8", 9.8), ("9,8", 9.8), (" -1,5 ", -1.5), ("−2", -2.0), ("1e3", 1000.0), (3, 3.0),
])
def test_parse_number(raw, expected):
    assert parse_number(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["", "abc", "nan", "inf", None, "1,2,3"])
def test_parse_number_invalid(raw):
    with pytest.raises((ValueError, TypeError)):
        parse_number(raw)


def test_numeric_exact_without_tolerance():
    assert check_numeric("6", 6)
    assert check_numeric("6,0", 6)
    assert not check_numeric("6.01", 6)


def test_numeric_absolute_tolerance_boundaries():
    # 20 ± 0,5 → верно от 19,5 до 20,5 включительно
    assert check_numeric("19.5", 20, 0.5, "abs")
    assert check_numeric("20,5", 20, 0.5, "abs")
    assert check_numeric("20.2", 20, 0.5, "abs")
    assert not check_numeric("20.51", 20, 0.5, "abs")
    assert not check_numeric("19.49", 20, 0.5, "abs")


def test_numeric_percent_tolerance():
    # 0,225 ± 2% → допуск 0,0045
    assert check_numeric("0,2295", 0.225, 2, "percent")
    assert check_numeric("0.2205", 0.225, 2, "percent")
    assert not check_numeric("0.23", 0.225, 2, "percent")


def test_numeric_percent_tolerance_negative_answer():
    assert check_numeric("-102", -100, 2, "percent")
    assert not check_numeric("-103", -100, 2, "percent")


def test_numeric_float_representation():
    assert check_numeric("0.3", 0.1 + 0.2)


def test_numeric_garbage_is_wrong():
    q = make_question("numeric", numeric_answer=5, tolerance=1, tolerance_type="abs")
    assert grade_question(q, "пять") == (False, 0)
    assert grade_question(q, "") == (False, 0)
    assert grade_question(q, "5,9") == (True, 1)


# ---------- Текстовый ответ ----------

def test_text_ignores_case_and_spaces():
    assert check_text("  НьюТон ", ["ньютон"])
    assert check_text("ньютон метр", ["Ньютон-метр", "ньютонметр"])
    assert check_text("Ёж", ["еж"])
    assert not check_text("ньютоны", ["ньютон"])
    assert not check_text("", ["ньютон"])


def test_text_question_multiple_accepted_answers():
    q = make_question("text", text_answers="ньютон\nН\n", points=2)
    assert grade_question(q, "н") == (True, 2)
    assert grade_question(q, "джоуль") == (False, 0)


def test_normalize_text():
    assert normalize_text(" A b\tC ") == "abc"


def test_text_answer_is_trimmed_and_limited():
    q = make_question("text", text_answers="x")
    assert coerce_answer(q, "  ответ  ") == "ответ"
    assert len(coerce_answer(q, "я" * 1000)) == 200
