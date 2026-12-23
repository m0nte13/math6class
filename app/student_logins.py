"""Логины учеников из списка «Фамилия Имя».

Три способа (выбирает учитель при создании класса):

* код — «6Б-01», «6Б-02»… по порядку списка. Фамилии на сайте не хранятся,
  таблицу «код → ученик» учитель держит у себя (рекомендуется, 152-ФЗ);
* фамилия — «Петров»; при совпадении добавляется буква имени: «Петров И»,
  затем полное «Петров Иван», затем «Петров Иван 2»;
* фамилия и имя — «Петров Иван».
"""
import re
from collections import Counter

from .models import User
from .utils import normalize_class

MIN_LEN, MAX_LEN = 3, 30


def split_name(full_name):
    parts = User.clean_nickname(full_name).split(" ")
    return parts[0], (parts[1] if len(parts) > 1 else "")


def build_codes(full_names, school_class):
    """[(ФИО, код)]: нумерация продолжает уже существующие коды этого класса."""
    prefix = normalize_class(school_class)
    pattern = re.compile(re.escape(prefix) + r"-(\d+)")
    taken = [
        int(m.group(1))
        for (nickname,) in User.query.with_entities(User.nickname).filter(User.nickname.like(f"{prefix}-%"))
        if (m := pattern.fullmatch(nickname))
    ]
    number = max(taken, default=0)
    result = []
    for full in full_names:
        number += 1
        code = f"{prefix}-{number:02d}"
        while User.find_by_nickname(code):  # на случай кода, созданного вручную
            number += 1
            code = f"{prefix}-{number:02d}"
        result.append((User.clean_nickname(full), code))
    return result


def build_logins(full_names, surname_only=True, is_taken=None):
    """Возвращает [(ФИО, логин)] в том же порядке.

    is_taken(логин) -> bool проверяет занятость в базе (по умолчанию — запрос к User).
    """
    is_taken = is_taken or (lambda login: User.find_by_nickname(login) is not None)
    names = [User.clean_nickname(n) for n in full_names]
    surname_counts = Counter(User.make_key(split_name(n)[0]) for n in names)
    used = set()
    result = []

    def free(login):
        return MIN_LEN <= len(login) <= MAX_LEN and User.make_key(login) not in used and not is_taken(login)

    for full in names:
        surname, first = split_name(full)
        candidates = []
        if surname_only:
            if surname_counts[User.make_key(surname)] == 1:
                candidates.append(surname)
            if first:
                candidates.append(f"{surname} {first[0]}")
        candidates.append(full)
        login = next((c for c in candidates if free(c)), None)
        number = 2
        while login is None:
            candidate = f"{full[:MAX_LEN - 3]} {number}"
            login = candidate if free(candidate) else None
            number += 1
        used.add(User.make_key(login))
        result.append((full, login))
    return result
