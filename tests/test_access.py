"""Права доступа, вход, защита ответов, CSRF — через HTTP-клиент."""
import pytest
from flask import g

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Attempt, Group, LoginLog, User
from app.models import Test as QuizModel  # имя на «Test» pytest принял бы за набор тестов
from app.models import TestIdentityLimit as IdentityLimit
from app.services import start_attempt, visible_tests_for

from .conftest import correct_answers, login_teacher, make_user, use_student_session

TEACHER_PAGES = [
    "/teacher/",
    "/teacher/tests",
    "/teacher/tests/new",
    "/teacher/results",
    "/teacher/results/export.xlsx",
    "/teacher/results/export.csv",
    "/teacher/students",
    "/teacher/groups",
    "/teacher/logins",
]


@pytest.mark.parametrize("url", TEACHER_PAGES)
def test_anonymous_redirected_from_teacher_pages(client, url):
    response = client.get(url)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


@pytest.mark.parametrize("url", TEACHER_PAGES)
def test_student_forbidden_on_teacher_pages(client, student, url):
    use_student_session(client, "vasya")
    assert client.get(url).status_code == 403


def test_student_cannot_post_to_teacher_routes(client, student, quiz):
    use_student_session(client, "vasya")
    assert client.post(f"/teacher/tests/{quiz.id}/delete").status_code == 403
    assert client.post(f"/teacher/students/{student.id}/reset-password").status_code == 403


@pytest.mark.parametrize("url", TEACHER_PAGES)
def test_teacher_sees_teacher_pages(client, teacher, quiz, url):
    login_teacher(client, "teacherpass")
    assert client.get(url).status_code == 200


def test_teacher_forbidden_on_student_pages(client, teacher):
    login_teacher(client, "teacherpass")
    assert client.get("/student/").status_code == 403


def test_teacher_form_only_accepts_teacher_password(client, teacher, student):
    page = client.get("/login/teacher").get_data(as_text=True)
    assert 'name="nickname"' not in page
    assert 'name="password"' in page
    assert login_teacher(client, "secret123").status_code == 200
    assert client.get("/teacher/").status_code == 302
    assert login_teacher(client, "teacherpass").location == "/teacher/"


def test_config_selects_teacher_account_when_there_are_several(app, client, teacher):
    make_user("second", role=User.ROLE_TEACHER, password="second-password")
    assert login_teacher(client, "teacherpass").status_code == 200
    app.config["TEACHER_NICKNAME"] = "second"
    assert login_teacher(client, "teacherpass").status_code == 200
    assert login_teacher(client, "second-password").location == "/teacher/"


def test_teacher_cannot_login_via_student_form(client, teacher):
    response = client.post("/login", data={"nickname": "teacher", "password": "teacherpass"})
    assert response.status_code == 200
    assert 'name="surname"' in response.get_data(as_text=True)
    assert client.get("/teacher/").status_code == 302


def test_student_cannot_open_foreign_attempt(client, student, other_student, quiz):
    quiz.target_class = None
    db.session.commit()
    foreign = start_attempt(other_student, quiz)
    use_student_session(client, "vasya")
    assert client.get(f"/student/attempt/{foreign.id}").status_code == 404
    assert client.get(f"/student/attempt/{foreign.id}/result").status_code == 404
    assert client.post(f"/student/attempt/{foreign.id}/save", json={"answers": {}}).status_code == 404
    assert client.post(f"/student/attempt/{foreign.id}/submit").status_code == 404


def test_student_cannot_open_test_of_other_class(client, other_student, quiz):
    use_student_session(client, "petya")
    assert client.get(f"/student/test/{quiz.id}").status_code == 404
    assert client.post(f"/student/test/{quiz.id}/start").status_code == 404


def test_group_assignment_gives_access(client, other_student, quiz):
    group = Group(name="Кружок")
    group.members.append(other_student)
    quiz.group = group
    db.session.commit()
    use_student_session(client, "petya")
    assert client.get(f"/student/test/{quiz.id}").status_code == 200


def test_correct_answers_not_in_test_page(client, student, quiz):
    use_student_session(client, "vasya")
    response = client.post(f"/student/test/{quiz.id}/start")
    page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert "is_correct" not in page
    assert "9.8" not in page                 # правильный числовой ответ
    assert "Ньютон" not in page              # правильный текстовый ответ
    assert "верно" not in page


def test_full_flow_save_submit_result(client, student, quiz):
    use_student_session(client, "vasya")
    start = client.post(f"/student/test/{quiz.id}/start")
    attempt_id = int(start.headers["Location"].rstrip("/").split("/")[-1])
    answers = {str(k): v for k, v in correct_answers(quiz).items()}
    saved = client.post(f"/student/attempt/{attempt_id}/save", json={"answers": answers})
    assert saved.get_json()["ok"] is True
    client.post(f"/student/attempt/{attempt_id}/event", json={"type": "hidden"})
    client.post(f"/student/attempt/{attempt_id}/event", json={"type": "hidden"})
    client.post(f"/student/attempt/{attempt_id}/submit", data={})
    attempt = db.session.get(Attempt, attempt_id)
    assert attempt.status == Attempt.STATUS_FINISHED
    assert attempt.score == 5
    assert attempt.tab_switches == 2


def test_result_hides_answers_unless_allowed(client, student, quiz):
    use_student_session(client, "vasya")
    attempt = start_attempt(student, quiz)
    client.post(f"/student/attempt/{attempt.id}/submit", data={})
    page = client.get(f"/student/attempt/{attempt.id}/result").get_data(as_text=True)
    assert "Правильный ответ" not in page

    quiz.show_answers = True
    db.session.commit()
    page = client.get(f"/student/attempt/{attempt.id}/result").get_data(as_text=True)
    assert "Правильный ответ" in page


def test_self_registration_disabled(client):
    """Аккаунты создаёт только учитель: страницы регистрации нет, ссылок на неё тоже."""
    data = {"nickname": "Хакер", "school_class": "9А", "password": "123456", "password2": "123456"}
    assert client.get("/register").status_code == 404
    assert client.post("/register", data=data).status_code == 404
    assert User.find_by_nickname("Хакер") is None
    for url in ("/", "/login"):
        page = client.get(url).get_data(as_text=True)
        assert "/register" not in page
        assert "Зарегистр" not in page


@pytest.mark.parametrize(("field", "value"), [
    ("surname", "Ivanov"),
    ("first_name", "Иван2"),
    ("first_name", "Іван"),
    ("school_class", "9A"),
    ("school_class", "12Б"),
    ("school_class", ""),
])
def test_student_details_reject_invalid_values(client, field, value):
    data = {"surname": "Иванов", "first_name": "Пётр", "school_class": "9А", field: value}
    assert client.post("/login", data=data).status_code == 200
    assert User.query.count() == 0


def test_student_details_flow(app, quiz):
    quiz_id = quiz.id
    first, second = app.test_client(), app.test_client()
    data = {"surname": "Иванова-Петрова", "first_name": "Алёна", "school_class": "9 а"}
    assert first.post("/", data=data).headers["Location"] == "/student/"
    response = first.post(f"/student/test/{quiz_id}/start")
    assert response.headers["Location"].startswith("/student/attempt/")
    attempt = Attempt.query.one()
    assert attempt.user.school_class == "9А"
    assert attempt.user.nickname == "Иванова-Петрова Алёна"
    # The fixture shares an app context across requests, including Flask-Login's cache.
    g.pop("_login_user", None)
    assert second.post("/login", data={"surname": "иванова-петрова", "first_name": "АЛЕНА",
                                       "school_class": "9-А"}).status_code == 302
    assert second.get(response.headers["Location"]).status_code == 404
    assert User.query.count() == 1


@pytest.mark.parametrize("submit", [False, True])
def test_identity_limit_survives_new_browser_session(app, quiz, submit):
    quiz.max_attempts = 1
    db.session.add(IdentityLimit(test_id=quiz.id))
    db.session.commit()
    test_url = f"/student/test/{quiz.id}"

    first = app.test_client()
    first.post("/login", data={"surname": "Семёнов", "first_name": "Пётр", "school_class": "9А"})
    attempt_url = first.post(f"{test_url}/start").location
    assert attempt_url.startswith("/student/attempt/")
    if submit:
        first.post(f"{attempt_url}/submit")

    g.pop("_login_user", None)
    second = app.test_client()
    second.post("/login", data={"surname": " семенов ", "first_name": "петр", "school_class": "9-а"})
    assert "Попытки для этого теста закончились." in second.get(test_url).get_data(as_text=True)
    assert second.post(f"{test_url}/start").location == "/student/"
    assert Attempt.query.count() == 1
    assert second.get(attempt_url).status_code == 404

    g.pop("_login_user", None)
    third = app.test_client()
    third.post("/login", data={"surname": "Семёнов", "first_name": "Пётр", "school_class": "9Б"})
    assert third.post(f"{test_url}/start").location.startswith("/student/attempt/")
    assert Attempt.query.count() == 2


def test_teacher_login_is_logged(app, client, teacher):
    from datetime import timedelta
    from app.utils import utcnow

    days = app.config["LOGIN_LOG_RETENTION_DAYS"]
    db.session.add(LoginLog(nickname="старая", success=True, created_at=utcnow() - timedelta(days=days + 1)))
    db.session.commit()
    login_teacher(client, "wrong")
    login_teacher(client, "teacherpass")
    records = LoginLog.query.order_by(LoginLog.id).all()
    assert [r.nickname for r in records] == ["неизвестный логин", "teacher"]
    assert [r.success for r in records] == [False, True]
    assert records[1].user_id == teacher.id
    assert all(r.ip is None and r.user_agent is None for r in records)


def test_old_ips_are_erased_on_startup(tmp_path):
    """IP, записанные раньше, стираются при запуске сайта."""
    from app import create_app
    from app.config import TestConfig

    db_file = tmp_path / "old.db"
    cfg = type("Cfg", (TestConfig,), {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}", "UPLOAD_FOLDER": tmp_path})
    app = create_app(cfg)
    with app.app_context():
        db.session.add(LoginLog(nickname="x", ip="1.2.3.4", user_agent="Firefox", success=True))
        db.session.commit()
        db.session.remove()
    app = create_app(cfg)
    with app.app_context():
        record = LoginLog.query.one()
        assert record.ip is None and record.user_agent is None
        db.session.remove()


def test_login_rate_limit(app, client, teacher):
    for _ in range(app.config["LOGIN_MAX_FAILURES"]):
        login_teacher(client, "wrong")
    # Даже верный пароль не пускает, пока действует блокировка
    response = login_teacher(client, "teacherpass")
    assert response.status_code == 429
    assert client.get("/student/").status_code == 302


def test_open_redirect_blocked(client, student):
    response = client.post("/login?next=https://evil.example.com/", data={"surname": "Иванов", "first_name": "Пётр", "school_class": "9А"})
    assert response.headers["Location"].endswith("/student/")


def test_csrf_required_when_enabled(tmp_path):
    class CsrfConfig(TestConfig):
        WTF_CSRF_ENABLED = True
        UPLOAD_FOLDER = tmp_path

    app = create_app(CsrfConfig)
    with app.app_context():
        client = app.test_client()
        assert client.post("/login", data={"nickname": "x", "password": "y"}).status_code == 400
        assert client.post("/logout").status_code == 400
        db.drop_all()


def test_teacher_can_view_attempt_detail_and_stats(client, teacher, student, quiz):
    attempt = start_attempt(student, quiz)
    login_teacher(client, "teacherpass")
    client.get("/teacher/")  # закрывает просроченные попытки, ничего не ломает
    from app.services import submit_attempt
    submit_attempt(attempt, correct_answers(quiz))
    assert client.get(f"/teacher/attempts/{attempt.id}").status_code == 200
    stats = client.get(f"/teacher/tests/{quiz.id}/stats")
    assert stats.status_code == 200
    assert "100%" in stats.get_data(as_text=True)
    xlsx = client.get("/teacher/results/export.xlsx")
    assert xlsx.data[:2] == b"PK"  # .xlsx — это zip-архив
    csv_text = client.get("/teacher/results/export.csv").data.decode("utf-8-sig")
    assert "vasya" in csv_text


def test_teacher_creates_test_and_question(client, teacher):
    login_teacher(client, "teacherpass")
    response = client.post("/teacher/tests/new", data={
        "title": "Новый", "subject": "math", "group_id": "0", "max_attempts": "1", "is_published": "y",
    })
    assert response.status_code == 302
    test_url = response.headers["Location"]
    test_id = int(test_url.rstrip("/").split("/")[-1])
    response = client.post(f"/teacher/tests/{test_id}/questions/new", data={
        "type": "single", "text": "Сколько будет $2+2$?", "points": "1", "tolerance_type": "abs",
        "option_id": ["", "", ""], "option_text": ["3", "4", ""], "option_correct": ["1"],
    })
    assert response.status_code == 302
    page = client.get(f"/teacher/tests/{test_id}").get_data(as_text=True)
    assert "Сколько будет" in page


def test_teacher_hides_and_deletes_test_from_list(client, teacher, student, quiz):
    login_teacher(client, "teacherpass")
    page = client.get("/teacher/tests").get_data(as_text=True)
    assert f"/teacher/tests/{quiz.id}/toggle" in page
    assert f"/teacher/tests/{quiz.id}/delete" in page

    # «Скрыть» — ученик не видит тест, результаты остаются
    start_attempt(student, quiz)
    assert quiz in visible_tests_for(student)
    client.post(f"/teacher/tests/{quiz.id}/toggle")
    assert quiz.is_published is False
    assert quiz not in visible_tests_for(student)
    assert Attempt.query.count() == 1

    # «Удалить» — тест и результаты удаляются навсегда
    client.post(f"/teacher/tests/{quiz.id}/delete")
    assert db.session.get(QuizModel, quiz.id) is None
    assert Attempt.query.count() == 0


def test_teacher_deletes_all_tests(client, teacher, student, quiz):
    db.session.add(QuizModel(title="Второй", subject="math", is_published=True))
    db.session.commit()
    start_attempt(student, quiz)
    login_teacher(client, "teacherpass")
    assert "/teacher/tests/delete-all" in client.get("/teacher/tests").get_data(as_text=True)

    response = client.post("/teacher/tests/delete-all")
    assert response.status_code == 302
    assert QuizModel.query.count() == 0
    assert Attempt.query.count() == 0
    assert User.query.count() == 2  # ученики и учитель остаются
    assert "/teacher/tests/delete-all" not in client.get("/teacher/tests").get_data(as_text=True)


def test_student_cannot_delete_all_tests(client, student, quiz):
    use_student_session(client, "vasya")
    assert client.post("/teacher/tests/delete-all").status_code == 403
    assert QuizModel.query.count() == 1


def test_no_privacy_page_and_consent_form(client, teacher):
    """Политика и бланк согласия убраны с сайта по решению учителя."""
    assert client.get("/privacy").status_code == 404
    assert "/privacy" not in client.get("/").get_data(as_text=True)
    login_teacher(client, "teacherpass")
    assert client.get("/teacher/consent").status_code == 404
    assert "Бланк согласия" not in client.get("/teacher/students").get_data(as_text=True)


def test_home_page_shows_student_form(client):
    page = client.get("/").get_data(as_text=True)
    assert "Услуги" not in page
    assert "Контакты" not in page
    assert "Обо мне" not in page
    assert "Данные ученика" not in page
    assert '<span class="brand-text">Тесты</span>' in page
    for name in ("surname", "first_name", "school_class"):
        assert f'name="{name}"' in page


def test_teacher_question_validation(client, teacher, quiz):
    login_teacher(client, "teacherpass")
    response = client.post(f"/teacher/tests/{quiz.id}/questions/new", data={
        "type": "single", "text": "Без правильного", "points": "1", "tolerance_type": "abs",
        "option_id": ["", ""], "option_text": ["a", "b"],
    })
    assert response.status_code == 200
    assert "ровно один правильный" in response.get_data(as_text=True)
