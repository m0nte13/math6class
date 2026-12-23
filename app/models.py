"""Модели базы данных.

Все даты хранятся в UTC без tzinfo. В локальное время их переводят
фильтры шаблонов (см. utils.to_local).
"""
import json
import re
from secrets import token_hex

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .utils import class_matches, normalize_class, utcnow

# Логин-код ученика: класс и номер по списку, например «6Б-07».
# Старые записи учеников могут содержать код вместо имени.
CODE_RE = re.compile(r"(\d{1,2}) ?([A-Za-zА-Яа-яЁё]?) ?[-–—]? ?0*(\d{1,3})")

# Связь «многие-ко-многим»: ученик ↔ группа
group_members = db.Table(
    "group_members",
    db.Column("user_id", db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    db.Column("group_id", db.Integer, db.ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    ROLE_STUDENT = "student"
    ROLE_TEACHER = "teacher"

    id = db.Column(db.Integer, primary_key=True)
    nickname = db.Column(db.String(40), nullable=False)
    # Никнейм в нижнем регистре: уникальность без учёта регистра (в т. ч. для кириллицы)
    nickname_key = db.Column(db.String(40), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False, default=ROLE_STUDENT)
    school_class = db.Column(db.String(10), default="")
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime)

    groups = db.relationship("Group", secondary=group_members, back_populates="members")
    attempts = db.relationship("Attempt", back_populates="user", cascade="all, delete-orphan")

    @staticmethod
    def clean_nickname(nickname):
        """Убирает лишние пробелы; код ученика приводит к виду «6Б-07»."""
        clean = " ".join((nickname or "").split())
        match = CODE_RE.fullmatch(clean)
        if match:
            # «6б-7», «6 Б 07», «6б07» → «6Б-07»
            clean = f"{normalize_class(match.group(1) + match.group(2))}-{int(match.group(3)):02d}"
        return clean

    @classmethod
    def make_key(cls, nickname):
        # Без учёта регистра, лишних пробелов и разницы «ё»/«е»: «тетеркин» = «Тетёркин»
        return cls.clean_nickname(nickname).casefold().replace("ё", "е")

    @classmethod
    def find_by_nickname(cls, nickname):
        return cls.query.filter_by(nickname_key=cls.make_key(nickname)).first()

    def set_nickname(self, nickname):
        self.nickname = self.clean_nickname(nickname)
        self.nickname_key = self.make_key(nickname)

    @classmethod
    def for_student_session(cls, full_name, school_class):
        # Отдельный ключ профиля позволяет хранить учеников с одним именем в разных классах.
        key = f"{cls.make_key(full_name)[:23]}#{token_hex(8)}"
        return cls(nickname=full_name, nickname_key=key, password_hash="!",
                   role=cls.ROLE_STUDENT, school_class=normalize_class(school_class))

    @property
    def is_student_session(self):
        return self.is_student and "#" in (self.nickname_key or "")

    def get_id(self):
        if self.is_student_session:
            return f"{self.id}:{self.nickname_key.rsplit('#', 1)[1]}"
        return super().get_id()

    def set_class(self, value):
        self.school_class = normalize_class(value)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_teacher(self):
        return self.role == self.ROLE_TEACHER

    @property
    def is_student(self):
        return self.role == self.ROLE_STUDENT

    def __repr__(self):
        return f"<User {self.nickname}>"


class Group(db.Model):
    __tablename__ = "groups"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    description = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=utcnow)

    members = db.relationship(
        "User", secondary=group_members, back_populates="groups", order_by="User.nickname_key"
    )
    tests = db.relationship("Test", back_populates="group")


class StudentIdentity(db.Model):
    __tablename__ = "student_identities"

    name_key = db.Column(db.String(40), primary_key=True)
    school_class = db.Column(db.String(10), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
                        nullable=False, unique=True)
    user = db.relationship("User")


class Test(db.Model):
    __tablename__ = "tests"

    SUBJECTS = {"physics": "Физика", "math": "Математика"}

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    subject = db.Column(db.String(20), nullable=False, default="math")
    # Кому назначен: класс («9» — вся параллель, «9А» — один класс) и/или группа.
    # Если не указано ни то, ни другое, тест виден всем ученикам.
    target_class = db.Column(db.String(10))
    group_id = db.Column(db.Integer, db.ForeignKey("groups.id", ondelete="SET NULL"))
    time_limit = db.Column(db.Integer)  # минуты, None — без ограничения
    max_attempts = db.Column(db.Integer, nullable=False, default=1)  # 0 — без ограничения
    opens_at = db.Column(db.DateTime)
    closes_at = db.Column(db.DateTime)
    shuffle_questions = db.Column(db.Boolean, nullable=False, default=False)
    shuffle_options = db.Column(db.Boolean, nullable=False, default=False)
    show_answers = db.Column(db.Boolean, nullable=False, default=False)
    is_published = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    group = db.relationship("Group", back_populates="tests")
    questions = db.relationship(
        "Question", back_populates="test", order_by="Question.position", cascade="all, delete-orphan"
    )
    attempts = db.relationship("Attempt", back_populates="test", cascade="all, delete-orphan")

    @property
    def subject_label(self):
        return self.SUBJECTS.get(self.subject, self.subject)

    @property
    def max_score(self):
        return sum(q.points for q in self.questions)

    def is_open(self, now=None):
        now = now or utcnow()
        if self.opens_at and now < self.opens_at:
            return False
        if self.closes_at and now > self.closes_at:
            return False
        return True

    def is_assigned_to(self, user):
        if not self.target_class and not self.group_id:
            return True
        if self.target_class and class_matches(self.target_class, user.school_class):
            return True
        if self.group_id and any(g.id == self.group_id for g in user.groups):
            return True
        return False

    @property
    def audience_label(self):
        parts = []
        if self.target_class:
            parts.append(f"{self.target_class} класс")
        if self.group:
            parts.append(f"группа «{self.group.name}»")
        return ", ".join(parts) if parts else "все ученики"


class TestIdentityLimit(db.Model):
    """Для этих тестов лимит попыток действует между ученическими сеансами."""

    __tablename__ = "test_identity_limits"

    test_id = db.Column(db.Integer, db.ForeignKey("tests.id", ondelete="CASCADE"), primary_key=True)


class Question(db.Model):
    __tablename__ = "questions"

    TYPES = {
        "single": "Один вариант",
        "multiple": "Несколько вариантов",
        "numeric": "Числовой ответ",
        "text": "Короткий текст",
    }

    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey("tests.id", ondelete="CASCADE"), nullable=False)
    type = db.Column(db.String(10), nullable=False, default="single")
    text = db.Column(db.Text, nullable=False)  # поддерживает LaTeX: $...$ и $$...$$
    image_filename = db.Column(db.String(255))
    points = db.Column(db.Float, nullable=False, default=1)
    position = db.Column(db.Integer, nullable=False, default=0)
    # Для числового ответа
    numeric_answer = db.Column(db.Float)
    tolerance = db.Column(db.Float, default=0)
    tolerance_type = db.Column(db.String(10), default="abs")  # abs | percent
    # Для текстового ответа: допустимые варианты, по одному на строку
    text_answers = db.Column(db.Text)

    test = db.relationship("Test", back_populates="questions")
    options = db.relationship(
        "Option", back_populates="question", order_by="Option.position", cascade="all, delete-orphan"
    )
    answers = db.relationship("Answer", back_populates="question", cascade="all, delete-orphan")

    @property
    def type_label(self):
        return self.TYPES.get(self.type, self.type)

    @property
    def has_options(self):
        return self.type in ("single", "multiple")

    def get_text_answers(self):
        return [line.strip() for line in (self.text_answers or "").splitlines() if line.strip()]


class Option(db.Model):
    __tablename__ = "options"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)

    question = db.relationship("Question", back_populates="options")


class Attempt(db.Model):
    __tablename__ = "attempts"

    STATUS_IN_PROGRESS = "in_progress"
    STATUS_FINISHED = "finished"
    STATUS_EXPIRED = "expired"
    STATUS_LABELS = {
        "in_progress": "В процессе",
        "finished": "Сдан",
        "expired": "Сдан по таймеру",
    }

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    test_id = db.Column(db.Integer, db.ForeignKey("tests.id", ondelete="CASCADE"), nullable=False, index=True)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    deadline_at = db.Column(db.DateTime)  # вычисляет сервер при старте
    finished_at = db.Column(db.DateTime)
    score = db.Column(db.Float, nullable=False, default=0)
    max_score = db.Column(db.Float, nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default=STATUS_IN_PROGRESS, index=True)
    tab_switches = db.Column(db.Integer, nullable=False, default=0)
    question_order = db.Column(db.Text, default="[]")  # JSON: [id вопроса, ...]
    option_order = db.Column(db.Text, default="{}")  # JSON: {"id вопроса": [id варианта, ...]}

    user = db.relationship("User", back_populates="attempts")
    test = db.relationship("Test", back_populates="attempts")
    answers = db.relationship("Answer", back_populates="attempt", cascade="all, delete-orphan")
    browser = db.relationship("AttemptBrowser", uselist=False, cascade="all, delete-orphan")

    @property
    def is_finished(self):
        return self.status != self.STATUS_IN_PROGRESS

    @property
    def status_label(self):
        return self.STATUS_LABELS.get(self.status, self.status)

    @property
    def percent(self):
        if not self.max_score:
            return 0.0
        return round(self.score / self.max_score * 100, 1)

    @property
    def duration_seconds(self):
        if not self.finished_at:
            return None
        return (self.finished_at - self.started_at).total_seconds()

    def get_question_order(self):
        return json.loads(self.question_order or "[]")

    def get_option_order(self):
        return json.loads(self.option_order or "{}")

    def ordered_questions(self):
        """Вопросы в порядке, зафиксированном при старте. Новые вопросы — в конце."""
        by_id = {q.id: q for q in self.test.questions}
        result = [by_id.pop(qid) for qid in self.get_question_order() if qid in by_id]
        result.extend(by_id.values())
        return result

    def ordered_options(self, question):
        order = self.get_option_order().get(str(question.id), [])
        by_id = {o.id: o for o in question.options}
        result = [by_id.pop(oid) for oid in order if oid in by_id]
        result.extend(by_id.values())
        return result

    def answers_by_question(self):
        return {a.question_id: a for a in self.answers}


class AttemptBrowser(db.Model):
    __tablename__ = "attempt_browsers"

    attempt_id = db.Column(db.Integer, db.ForeignKey("attempts.id", ondelete="CASCADE"), primary_key=True)
    token = db.Column(db.String(32), nullable=False)


class Answer(db.Model):
    __tablename__ = "answers"
    __table_args__ = (db.UniqueConstraint("attempt_id", "question_id", name="uq_answer_attempt_question"),)

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    value = db.Column(db.Text)  # JSON: id варианта, список id или строка
    is_correct = db.Column(db.Boolean)
    points_awarded = db.Column(db.Float, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    attempt = db.relationship("Attempt", back_populates="answers")
    question = db.relationship("Question", back_populates="answers")

    def get_value(self):
        return json.loads(self.value) if self.value else None

    def set_value(self, value):
        self.value = json.dumps(value, ensure_ascii=False)


class LoginLog(db.Model):
    __tablename__ = "login_log"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    nickname = db.Column(db.String(40), nullable=False)  # как ввели в форме
    # Больше не заполняются: IP-адреса и данные браузера не храним (152-ФЗ).
    # Колонки оставлены, чтобы не менять схему существующей базы.
    ip = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))
    success = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    user = db.relationship("User")
