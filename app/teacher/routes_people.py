"""Кабинет учителя: ученики, группы, журнал входов."""
import re

from flask import abort, flash, make_response, redirect, render_template, request, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from ..auth.forms import NAME_RE
from ..extensions import db
from ..models import Attempt, Group, LoginLog, StudentIdentity, Test, User
from ..student_logins import build_codes, build_logins
from ..utils import generate_password, normalize_class
from . import bp
from .forms import GroupForm, StudentBulkForm, StudentCreateForm, StudentForm

MAX_BULK_STUDENTS = 60


def _get_student(user_id):
    user = db.session.get(User, user_id)
    if user is None or not user.is_student:
        abort(404)
    return user


def _get_group(group_id):
    group = db.session.get(Group, group_id)
    if group is None:
        abort(404)
    return group


# ---------- Ученики ----------

@bp.route("/students")
def students():
    query = User.query.filter_by(role=User.ROLE_STUDENT)
    school_class = normalize_class(request.args.get("class", ""))
    if school_class:
        query = query.filter(
            (User.school_class == school_class) | User.school_class.op("GLOB")(f"{school_class}[^0-9]*")
            if school_class.isdigit()
            else User.school_class == school_class
        )
    group_id = request.args.get("group_id", type=int)
    if group_id:
        query = query.filter(User.groups.any(Group.id == group_id))
    nickname = (request.args.get("nickname") or "").strip().casefold()
    if nickname:
        query = query.filter(User.nickname_key.contains(nickname, autoescape=True))
    items = query.order_by(User.school_class, User.nickname_key).all()

    counts = dict(
        db.session.query(Attempt.user_id, func.count(Attempt.id)).group_by(Attempt.user_id).all()
    )
    classes = [
        c for (c,) in db.session.query(User.school_class)
        .filter(User.role == User.ROLE_STUDENT).distinct().order_by(User.school_class)
        if c
    ]
    return render_template(
        "teacher/students.html",
        students=items,
        counts=counts,
        classes=classes,
        groups=Group.query.order_by(Group.name).all(),
    )


def _new_student(nickname, school_class, password, group):
    student = User(role=User.ROLE_STUDENT)
    student.set_nickname(nickname)
    student.set_class(school_class)
    student.set_password(password)
    if group is not None:
        student.groups.append(group)
    db.session.add(student)
    return student


def _check_bulk_names(lines):
    """Проверяет список «Фамилия Имя». Возвращает (ФИО, ошибки).

    Занятость логинов здесь не проверяется: build_logins сам подберёт
    свободный логин для однофамильцев.
    """
    names, errors, seen = [], [], set()
    for number, line in enumerate(lines, start=1):
        name = User.clean_nickname(line)
        if not name:
            continue
        key = User.make_key(name)
        if not 3 <= len(name) <= 30:
            errors.append(f"Строка {number} «{name}»: нужно от 3 до 30 символов.")
        elif not re.match(NAME_RE, name):
            errors.append(f"Строка {number} «{name}»: только русские буквы, цифры, пробел и дефис.")
        elif key in seen:
            errors.append(f"Строка {number} «{name}»: повторяется в списке.")
        seen.add(key)
        names.append(name)
    if len(names) > MAX_BULK_STUDENTS:
        errors.append(f"За один раз можно создать не больше {MAX_BULK_STUDENTS} учеников.")
    return names, errors


@bp.route("/students/new", methods=["GET", "POST"])
def student_new():
    """Создание учеников учителем: по одному или списком на весь класс.

    Пароли показываются один раз на странице результата и в базе
    хранятся только как хэши.
    """
    groups = Group.query.order_by(Group.name).all()
    choices = [(0, "— не добавлять —")] + [(g.id, g.name) for g in groups]
    single = StudentCreateForm(prefix="one")
    bulk = StudentBulkForm(prefix="many")
    single.group_id.choices = choices
    bulk.group_id.choices = choices
    groups_by_id = {g.id: g for g in groups}
    created = []

    if request.form.get("mode") == "single" and single.validate_on_submit():
        if User.find_by_nickname(single.nickname.data):
            single.nickname.errors.append("Этот никнейм уже занят")
        else:
            password = (single.password.data or "").strip() or generate_password()
            student = _new_student(
                single.nickname.data, single.school_class.data, password,
                groups_by_id.get(single.group_id.data),
            )
            created.append((student, password, None))

    elif request.form.get("mode") == "bulk" and bulk.validate_on_submit():
        names, errors = _check_bulk_names(bulk.nicknames.data.splitlines())
        if not names:
            errors.append("Список учеников пуст.")
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            group = groups_by_id.get(bulk.group_id.data)
            if bulk.login_mode.data == "code":
                logins = build_codes(names, bulk.school_class.data)
            else:
                logins = build_logins(names, surname_only=bulk.login_mode.data == "surname")
            for full_name, login in logins:
                password = generate_password()
                student = _new_student(login, bulk.school_class.data, password, group)
                created.append((student, password, full_name))

    if created:
        db.session.commit()
        response = make_response(render_template("teacher/students_created.html", created=created))
        response.headers["Cache-Control"] = "no-store"  # страницу с паролями не кэшируем
        return response
    return render_template("teacher/student_new.html", single=single, bulk=bulk)


@bp.route("/students/<int:user_id>", methods=["GET", "POST"])
def student_detail(user_id):
    student = _get_student(user_id)
    form = StudentForm(obj=student)
    groups = Group.query.order_by(Group.name).all()
    if form.validate_on_submit():
        student.set_class(form.school_class.data)
        identity = StudentIdentity.query.filter_by(user_id=student.id).first()
        if identity:
            identity.school_class = student.school_class
        selected = {int(g) for g in request.form.getlist("groups") if g.isdigit()}
        student.groups = [g for g in groups if g.id in selected]
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("В этом классе уже есть ученик с такими фамилией и именем.", "warning")
            return redirect(url_for("teacher.student_detail", user_id=student.id))
        flash("Данные ученика сохранены.", "success")
        return redirect(url_for("teacher.student_detail", user_id=student.id))
    attempts = (
        Attempt.query.filter_by(user_id=student.id).order_by(Attempt.started_at.desc()).all()
    )
    logins = (
        LoginLog.query.filter_by(user_id=student.id).order_by(LoginLog.created_at.desc()).limit(10).all()
    )
    return render_template(
        "teacher/student_detail.html",
        student=student,
        form=form,
        groups=groups,
        attempts=attempts,
        logins=logins,
    )


@bp.route("/students/<int:user_id>/reset-password", methods=["POST"])
def student_reset_password(user_id):
    student = _get_student(user_id)
    password = generate_password()
    student.set_password(password)
    db.session.commit()
    flash(
        f"Новый пароль для «{student.nickname}»: {password} — передайте его ученику, "
        "больше он показан не будет.",
        "success",
    )
    return redirect(url_for("teacher.student_detail", user_id=student.id))


@bp.route("/students/<int:user_id>/delete", methods=["POST"])
def student_delete(user_id):
    student = _get_student(user_id)
    nickname = student.nickname
    db.session.delete(student)
    db.session.commit()
    flash(f"Ученик «{nickname}» и все его результаты удалены.", "info")
    return redirect(url_for("teacher.students"))


# ---------- Группы ----------

@bp.route("/groups", methods=["GET", "POST"])
def groups():
    form = GroupForm()
    if form.validate_on_submit():
        name = form.name.data.strip()
        if Group.query.filter_by(name=name).first():
            flash("Группа с таким названием уже есть.", "danger")
        else:
            group = Group(name=name, description=(form.description.data or "").strip())
            db.session.add(group)
            db.session.commit()
            flash("Группа создана. Добавьте в неё учеников.", "success")
            return redirect(url_for("teacher.group_detail", group_id=group.id))
    items = Group.query.order_by(Group.name).all()
    return render_template("teacher/groups.html", groups=items, form=form)


@bp.route("/groups/<int:group_id>", methods=["GET", "POST"])
def group_detail(group_id):
    group = _get_group(group_id)
    form = GroupForm(obj=group)
    students_list = (
        User.query.filter_by(role=User.ROLE_STUDENT).order_by(User.school_class, User.nickname_key).all()
    )
    if form.validate_on_submit():
        name = form.name.data.strip()
        duplicate = Group.query.filter(Group.name == name, Group.id != group.id).first()
        if duplicate:
            flash("Группа с таким названием уже есть.", "danger")
        else:
            group.name = name
            group.description = (form.description.data or "").strip()
            selected = {int(m) for m in request.form.getlist("members") if m.isdigit()}
            group.members = [s for s in students_list if s.id in selected]
            db.session.commit()
            flash("Группа сохранена.", "success")
            return redirect(url_for("teacher.group_detail", group_id=group.id))
    member_ids = {m.id for m in group.members}
    return render_template(
        "teacher/group_detail.html", group=group, form=form, students=students_list, member_ids=member_ids
    )


@bp.route("/groups/<int:group_id>/delete", methods=["POST"])
def group_delete(group_id):
    group = _get_group(group_id)
    Test.query.filter_by(group_id=group.id).update({"group_id": None})
    db.session.delete(group)
    db.session.commit()
    flash("Группа удалена. Тесты, назначенные ей, остались без группы.", "info")
    return redirect(url_for("teacher.groups"))


# ---------- Журнал входов ----------

@bp.route("/logins")
def logins():
    query = LoginLog.query
    nickname = (request.args.get("nickname") or "").strip()
    if nickname:
        query = query.filter(LoginLog.nickname.contains(nickname, autoescape=True))
    result = request.args.get("result", "")
    if result == "ok":
        query = query.filter(LoginLog.success.is_(True))
    elif result == "fail":
        query = query.filter(LoginLog.success.is_(False))
    pagination = query.order_by(LoginLog.created_at.desc()).paginate(
        page=request.args.get("page", 1, type=int),
        per_page=50,
        error_out=False,
    )
    return render_template("teacher/logins.html", pagination=pagination)
