"""Создание учеников учителем: по одному и списком."""
import re

import pytest

from app.models import Group, User

from .conftest import login_teacher, make_user, use_student_session


def _login_teacher(client):
    login_teacher(client, "teacherpass")


def test_teacher_creates_one_student_with_own_password(client, teacher):
    _login_teacher(client)
    response = client.post("/teacher/students/new", data={
        "mode": "single", "one-nickname": "Петров Иван", "one-school_class": "6в",
        "one-password": "parol123", "one-group_id": "0",
    })
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "parol123" in response.get_data(as_text=True)
    student = User.find_by_nickname("петров иван")
    assert student.is_student and student.school_class == "6В"
    assert student.check_password("parol123")



def test_generated_password_is_shown_and_works(client, teacher):
    _login_teacher(client)
    page = client.post("/teacher/students/new", data={
        "mode": "single", "one-nickname": "Сидорова Маша", "one-school_class": "6В", "one-group_id": "0",
    }).get_data(as_text=True)
    password = re.search(r'<code class="password">([^<]+)</code>', page).group(1)
    assert User.find_by_nickname("Сидорова Маша").check_password(password)


def test_bulk_creation_with_group(client, teacher, app):
    group = Group(name="6В-математика")
    from app.extensions import db
    db.session.add(group)
    db.session.commit()
    _login_teacher(client)
    page = client.post("/teacher/students/new", data={
        "mode": "bulk", "many-school_class": "6В", "many-group_id": str(group.id),
        "many-nicknames": "Петров Иван\n\n  Кузнецов   Артём \nОрлова Ника\n",
    }).get_data(as_text=True)
    assert "Созданы аккаунты: 3" in page
    passwords = re.findall(r'<code class="password">([^<]+)</code>', page)
    assert len(passwords) == 3
    # По умолчанию логин — код по порядку списка, фамилий на сайте нет
    artem = User.find_by_nickname("6В-02")
    assert artem.nickname == "6В-02"
    assert artem.check_password(passwords[1])
    assert artem.groups == [group]
    assert "Кузнецов Артём" in page  # имя видно только в таблице для раздачи
    assert User.find_by_nickname("Кузнецов Артём") is None
    assert not User.query.filter(User.nickname.contains("Кузнецов")).first()


def test_codes_continue_numbering(client, teacher):
    make_user("6В-01")
    make_user("6В-05")
    make_user("6Г-09")  # другой класс не мешает
    _login_teacher(client)
    page = client.post("/teacher/students/new", data={
        "mode": "bulk", "many-school_class": "6в", "many-group_id": "0", "many-login_mode": "code",
        "many-nicknames": "Петров Иван\nСидорова Мария",
    }).get_data(as_text=True)
    logins = re.findall(r'data-label="Логин"><strong>([^<]+)</strong>', page)
    assert logins == ["6В-06", "6В-07"]


@pytest.mark.parametrize("typed", ["6Б-07", "6б-7", "6б 07", "6 Б - 007", "6б07"])
def test_code_lookup_variants(app, typed):
    student = make_user("6Б-07")
    assert User.find_by_nickname(typed) == student


def test_bulk_surname_logins(client, teacher):
    make_user("Петров")  # фамилия уже занята учеником другого класса
    _login_teacher(client)
    page = client.post("/teacher/students/new", data={
        "mode": "bulk", "many-school_class": "6Б", "many-group_id": "0", "many-login_mode": "surname",
        "many-nicknames": "Петров Иван\nСидорова Мария\nИванов Олег\nИванов Илья\nИванова Анна\nТетёркин Глеб",
    }).get_data(as_text=True)
    assert "Созданы аккаунты: 6" in page
    logins = re.findall(r'data-label="Логин"><strong>([^<]+)</strong>', page)
    assert logins == ["Петров И", "Сидорова", "Иванов О", "Иванов И", "Иванова", "Тетёркин"]
    assert "Сидорова Мария" in page  # ФИО видно в таблице для раздачи
    assert User.find_by_nickname("сидорова").school_class == "6Б"


def test_build_logins_fallbacks():
    from app.student_logins import build_logins

    taken = {"петров", "петров и"}
    result = build_logins(
        ["Петров Иван", "Ли Мин", "Сидоров Пётр", "Сидоров Павел"],
        is_taken=lambda login: login.casefold() in taken,
    )
    assert result == [
        ("Петров Иван", "Петров Иван"),   # фамилия и «Петров И» заняты
        ("Ли Мин", "Ли М"),               # «Ли» короче 3 символов
        ("Сидоров Пётр", "Сидоров П"),
        ("Сидоров Павел", "Сидоров Павел"),  # «Сидоров П» уже взят однофамильцем
    ]


def test_nickname_lookup_ignores_yo(app):
    student = make_user("Тетёркин")
    assert User.find_by_nickname("тетеркин") == student


def test_bulk_creation_is_all_or_nothing(client, teacher):
    make_user("Орлова Ника")
    _login_teacher(client)
    response = client.post("/teacher/students/new", data={
        "mode": "bulk", "many-school_class": "6В", "many-group_id": "0",
        "many-nicknames": "Петров Иван\nорлова ника\nIvan\nПетров Иван",
    })
    text = response.get_data(as_text=True)
    assert "только русские буквы" in text  # Ivan
    assert "повторяется" in text           # Петров Иван дважды
    assert User.find_by_nickname("Петров Иван") is None


def test_single_duplicate_nickname_rejected(client, teacher, student):
    _login_teacher(client)
    response = client.post("/teacher/students/new", data={
        "mode": "single", "one-nickname": "Вася", "one-school_class": "6В", "one-group_id": "0",
    })
    assert response.status_code == 200
    make = client.post("/teacher/students/new", data={
        "mode": "single", "one-nickname": "Вася", "one-school_class": "6В", "one-group_id": "0",
    })
    assert "уже занят" in make.get_data(as_text=True)


@pytest.mark.parametrize("nickname", ["new_kid", "Ivan", "Иван_2", "Петя!", "2Петя"])
def test_nickname_must_be_russian(client, teacher, nickname):
    _login_teacher(client)
    response = client.post("/teacher/students/new", data={
        "mode": "single", "one-nickname": nickname, "one-school_class": "6В", "one-group_id": "0",
    })
    assert response.status_code == 200
    assert "Русские буквы" in response.get_data(as_text=True)
    assert User.find_by_nickname(nickname) is None


def test_student_cannot_create_students(client, student):
    use_student_session(client, "vasya")
    assert client.get("/teacher/students/new").status_code == 403
    assert client.post("/teacher/students/new", data={"mode": "single"}).status_code == 403
