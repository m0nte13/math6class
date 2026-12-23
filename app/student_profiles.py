"""Общий профиль ученика и перенос результатов из старых сеансов."""
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .models import Attempt, AttemptBrowser, LoginLog, StudentIdentity, User
from .utils import normalize_class, utcnow


def student_profile(full_name, school_class):
    school_class = normalize_class(school_class)
    name_key = User.make_key(full_name)
    identity = db.session.get(StudentIdentity, (name_key, school_class))
    if identity is None:
        student = User.for_student_session(full_name.title(), school_class)
        identity = StudentIdentity(name_key=name_key, school_class=school_class, user=student)
        db.session.add(identity)
    identity.user.last_login_at = utcnow()
    try:
        db.session.commit()
    except IntegrityError:
        # Параллельная отправка той же формы могла первой создать профиль.
        db.session.rollback()
        identity = db.session.get(StudentIdentity, (name_key, school_class))
        if identity is None:
            raise
        identity.user.last_login_at = utcnow()
        db.session.commit()
    return identity.user


def merge_previous_student_sessions():
    existing = StudentIdentity.query.with_entities(StudentIdentity.user_id)
    students = (
        User.query.filter(User.role == User.ROLE_STUDENT, User.nickname_key.contains("#"),
                          User.id.not_in(existing))
        .order_by(User.id)
        .all()
    )
    if not students:
        return

    for student in students:
        name_key = User.make_key(student.nickname)
        school_class = normalize_class(student.school_class)
        identity = db.session.get(StudentIdentity, (name_key, school_class))
        token = student.get_id().partition(":")[2]
        for attempt in Attempt.query.filter_by(user_id=student.id):
            if attempt.browser is None:
                attempt.browser = AttemptBrowser(token=token)

        if identity is None:
            student.nickname = student.nickname.title()
            student.school_class = school_class
            db.session.add(StudentIdentity(name_key=name_key, school_class=school_class, user=student))
            continue

        primary = identity.user
        primary.groups.extend(group for group in student.groups if group not in primary.groups)
        if student.last_login_at and (not primary.last_login_at or student.last_login_at > primary.last_login_at):
            primary.last_login_at = student.last_login_at
        db.session.execute(update(Attempt).where(Attempt.user_id == student.id).values(user_id=primary.id))
        db.session.execute(update(LoginLog).where(LoginLog.user_id == student.id).values(user_id=primary.id))
        db.session.execute(delete(User).where(User.id == student.id))
    db.session.commit()
