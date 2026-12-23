"""Проверка ответов. Работает только на сервере.

Функции принимают любой объект с полями вопроса (модель Question
или SimpleNamespace в тестах), поэтому не зависят от базы данных.
"""
import math

MAX_TEXT_LENGTH = 200


def normalize_text(value):
    """Сравнение без учёта регистра, пробелов и разницы «ё»/«е»."""
    return "".join(str(value or "").split()).casefold().replace("ё", "е")


def parse_number(value):
    """Число из строки ученика: допускаем запятую, пробелы и унарный минус «−»."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        text = str(value or "").strip().replace(" ", "").replace(" ", "")
        text = text.replace(",", ".").replace("−", "-")
        if not text:
            raise ValueError("пустой ответ")
        number = float(text)
    if math.isnan(number) or math.isinf(number):
        raise ValueError("недопустимое число")
    return number


def allowed_error(correct, tolerance, tolerance_type):
    tolerance = abs(tolerance or 0)
    if tolerance_type == "percent":
        return abs(correct) * tolerance / 100
    return tolerance


def check_numeric(value, correct, tolerance=0, tolerance_type="abs"):
    if correct is None:
        return False
    try:
        number = parse_number(value)
    except (TypeError, ValueError):
        return False
    allowed = allowed_error(correct, tolerance, tolerance_type)
    # Небольшой запас на погрешность представления float (0.1 + 0.2 != 0.3)
    epsilon = 1e-9 * max(1.0, abs(correct))
    return abs(number - correct) <= allowed + epsilon


def check_text(value, accepted):
    answer = normalize_text(value)
    if not answer:
        return False
    return answer in {normalize_text(a) for a in accepted if normalize_text(a)}


def check_single(selected, correct_ids):
    return selected is not None and len(correct_ids) == 1 and {selected} == set(correct_ids)


def check_multiple(selected, correct_ids):
    # Засчитывается только полностью верный набор вариантов
    return bool(correct_ids) and set(selected or []) == set(correct_ids)


def coerce_answer(question, raw):
    """Приводит сырой ответ из формы/JSON к безопасному виду для хранения."""
    option_ids = {o.id for o in getattr(question, "options", [])}
    if question.type == "single":
        if isinstance(raw, list):
            raw = raw[0] if raw else None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        return value if value in option_ids else None
    if question.type == "multiple":
        if raw is None:
            return []
        if not isinstance(raw, list):
            raw = [raw]
        result = set()
        for item in raw:
            try:
                value = int(item)
            except (TypeError, ValueError):
                continue
            if value in option_ids:
                result.add(value)
        return sorted(result)
    # numeric и text
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    if raw is None:
        return ""
    return str(raw).strip()[:MAX_TEXT_LENGTH]


def grade_question(question, value):
    """Возвращает (верно ли, начисленные баллы)."""
    correct_ids = [o.id for o in getattr(question, "options", []) if o.is_correct]
    if question.type == "single":
        ok = check_single(value, correct_ids)
    elif question.type == "multiple":
        ok = check_multiple(value, correct_ids)
    elif question.type == "numeric":
        ok = check_numeric(value, question.numeric_answer, question.tolerance, question.tolerance_type)
    elif question.type == "text":
        ok = check_text(value, question.get_text_answers())
    else:
        ok = False
    return ok, (question.points if ok else 0)


def is_answered(question, value):
    if question.type == "multiple":
        return bool(value)
    if question.type == "single":
        return value is not None
    return bool(str(value or "").strip())


def describe_answer(question, value):
    """Человекочитаемый ответ ученика (для разбора)."""
    if not is_answered(question, value):
        return "— нет ответа —"
    if question.has_options:
        texts = {o.id: o.text for o in question.options}
        ids = value if isinstance(value, list) else [value]
        return "; ".join(texts.get(i, "(вариант удалён)") for i in ids)
    return str(value)


def describe_correct(question):
    """Правильный ответ (только для разбора на сервере)."""
    from .utils import format_number

    if question.has_options:
        return "; ".join(o.text for o in question.options if o.is_correct) or "—"
    if question.type == "numeric":
        result = format_number(question.numeric_answer)
        if question.tolerance:
            suffix = "%" if question.tolerance_type == "percent" else ""
            result += f" (± {format_number(question.tolerance)}{suffix})"
        return result
    return " / ".join(question.get_text_answers()) or "—"
