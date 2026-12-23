"""Общие фикстуры: приложение с базой в памяти, пользователи, тест с вопросами всех типов."""
import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Option, Question, Test, User


@pytest.fixture
def app(tmp_path):
    class Cfg(TestConfig):
        UPLOAD_FOLDER = tmp_path / "uploads"

    app = create_app(Cfg)
    with app.app_context():
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def make_user(nickname, role="student", school_class="9А", password="secret123"):
    user = User(role=role)
    user.set_nickname(nickname)
    user.set_class(school_class)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture
def teacher(app):
    return make_user("teacher", role="teacher", school_class="", password="teacherpass")


@pytest.fixture
def student(app):
    return make_user("vasya", school_class="9А")


@pytest.fixture
def other_student(app):
    return make_user("petya", school_class="10Б")


@pytest.fixture
def quiz(app):
    """Опубликованный тест для 9 классов: по вопросу каждого типа, всего 5 баллов."""
    test = Test(title="Проверочная", subject="physics", target_class="9", max_attempts=2, is_published=True)
    single = Question(type="single", text="2+2?", points=1, position=0)
    single.options = [Option(text="3", is_correct=False, position=0), Option(text="4", is_correct=True, position=1)]
    multiple = Question(type="multiple", text="Векторы?", points=2, position=1)
    multiple.options = [
        Option(text="скорость", is_correct=True, position=0),
        Option(text="масса", is_correct=False, position=1),
        Option(text="сила", is_correct=True, position=2),
    ]
    numeric = Question(type="numeric", text="g?", points=1, position=2,
                       numeric_answer=9.8, tolerance=0.1, tolerance_type="abs")
    text = Question(type="text", text="Единица силы?", points=1, position=3, text_answers="Ньютон\nН")
    test.questions = [single, multiple, numeric, text]
    db.session.add(test)
    db.session.commit()
    return test


def login_teacher(client, password):
    return client.post("/login/teacher", data={"password": password})


def use_student_session(client, nickname):
    """Attach a pre-existing fixture to the client when testing protected routes."""
    student = User.find_by_nickname(nickname)
    with client.session_transaction() as session:
        session["_user_id"] = student.get_id()
        session["_fresh"] = True


def correct_answers(test):
    """Полностью правильные ответы в формате автосохранения."""
    qs = {q.type: q for q in test.questions}
    return {
        qs["single"].id: next(o.id for o in qs["single"].options if o.is_correct),
        qs["multiple"].id: [o.id for o in qs["multiple"].options if o.is_correct],
        qs["numeric"].id: "9,8",
        qs["text"].id: "  ньютон ",
    }
