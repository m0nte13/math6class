"""Кабинет учителя: главная, конструктор тестов и вопросов."""
import os
from datetime import timedelta
from itertools import zip_longest
from uuid import uuid4

from flask import abort, current_app, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..grading import parse_number
from ..models import Attempt, Group, Option, Question, Test, User
from ..services import close_expired_attempts
from ..utils import local_to_utc, normalize_class, to_local, utcnow
from . import bp
from .forms import QuestionForm, TestForm

# Сигнатуры форматов: проверяем содержимое файла, а не только расширение
IMAGE_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


def _get_test(test_id):
    test = db.session.get(Test, test_id)
    if test is None:
        abort(404)
    return test


def _get_question(question_id):
    question = db.session.get(Question, question_id)
    if question is None:
        abort(404)
    return question


@bp.route("/")
def dashboard():
    close_expired_attempts()
    today = utcnow() - timedelta(days=1)
    stats = {
        "tests": Test.query.count(),
        "published": Test.query.filter_by(is_published=True).count(),
        "students": User.query.filter_by(role=User.ROLE_STUDENT).count(),
        "attempts_day": Attempt.query.filter(Attempt.started_at >= today).count(),
        "in_progress": Attempt.query.filter_by(status=Attempt.STATUS_IN_PROGRESS).count(),
    }
    recent = (
        Attempt.query.filter(Attempt.status != Attempt.STATUS_IN_PROGRESS)
        .order_by(Attempt.finished_at.desc())
        .limit(8)
        .all()
    )
    return render_template("teacher/dashboard.html", stats=stats, recent=recent)


# ---------- Тесты ----------

@bp.route("/tests")
def tests():
    subject = request.args.get("subject", "")
    query = Test.query
    if subject in Test.SUBJECTS:
        query = query.filter_by(subject=subject)
    items = query.order_by(Test.created_at.desc()).all()
    return render_template(
        "teacher/tests.html", tests=items, subject=subject, now=utcnow(), all_count=Test.query.count()
    )


def _fill_group_choices(form):
    groups = Group.query.order_by(Group.name).all()
    form.group_id.choices = [(0, "— без группы —")] + [(g.id, g.name) for g in groups]


def _apply_test_form(form, test):
    test.title = form.title.data.strip()
    test.description = (form.description.data or "").strip()
    test.subject = form.subject.data
    test.target_class = normalize_class(form.target_class.data) or None
    test.group_id = form.group_id.data or None
    test.time_limit = form.time_limit.data or None
    test.max_attempts = form.max_attempts.data or 0
    test.opens_at = local_to_utc(form.opens_at.data)
    test.closes_at = local_to_utc(form.closes_at.data)
    test.shuffle_questions = form.shuffle_questions.data
    test.shuffle_options = form.shuffle_options.data
    test.show_answers = form.show_answers.data
    test.is_published = form.is_published.data


@bp.route("/tests/new", methods=["GET", "POST"])
def test_new():
    form = TestForm()
    _fill_group_choices(form)
    if form.validate_on_submit():
        test = Test()
        _apply_test_form(form, test)
        db.session.add(test)
        db.session.commit()
        flash("Тест создан. Теперь добавьте вопросы.", "success")
        return redirect(url_for("teacher.test_detail", test_id=test.id))
    return render_template("teacher/test_form.html", form=form, test=None)


@bp.route("/tests/<int:test_id>/edit", methods=["GET", "POST"])
def test_edit(test_id):
    test = _get_test(test_id)
    form = TestForm(obj=test)
    _fill_group_choices(form)
    if request.method == "GET":
        form.group_id.data = test.group_id or 0
        form.opens_at.data = to_local(test.opens_at)
        form.closes_at.data = to_local(test.closes_at)
    if form.validate_on_submit():
        _apply_test_form(form, test)
        db.session.commit()
        flash("Настройки теста сохранены.", "success")
        return redirect(url_for("teacher.test_detail", test_id=test.id))
    return render_template("teacher/test_form.html", form=form, test=test)


@bp.route("/tests/<int:test_id>/delete", methods=["POST"])
def test_delete(test_id):
    test = _get_test(test_id)
    for question in test.questions:
        _remove_image_file(question.image_filename)
    db.session.delete(test)
    db.session.commit()
    flash(f"Тест «{test.title}» удалён вместе с результатами.", "info")
    return redirect(url_for("teacher.tests"))


@bp.route("/tests/delete-all", methods=["POST"])
def tests_delete_all():
    """Удаляет все тесты вместе с вопросами, картинками и результатами учеников."""
    items = Test.query.all()
    for test in items:
        for question in test.questions:
            _remove_image_file(question.image_filename)
        db.session.delete(test)
    db.session.commit()
    flash(f"Удалено тестов: {len(items)}. Результаты по ним тоже удалены.", "info")
    return redirect(url_for("teacher.tests"))


@bp.route("/tests/<int:test_id>/toggle", methods=["POST"])
def test_toggle(test_id):
    test = _get_test(test_id)
    test.is_published = not test.is_published
    db.session.commit()
    flash("Тест опубликован." if test.is_published else "Тест скрыт от учеников.", "info")
    return redirect(request.referrer or url_for("teacher.tests"))


@bp.route("/tests/<int:test_id>")
def test_detail(test_id):
    test = _get_test(test_id)
    return render_template("teacher/test_detail.html", test=test, now=utcnow())


# ---------- Вопросы ----------

def _remove_image_file(filename):
    if not filename:
        return
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
    if os.path.isfile(path):
        os.remove(path)


def _save_image(storage):
    """Сохраняет картинку под случайным именем. Возвращает имя файла или None."""
    if not storage or not storage.filename:
        return None
    ext = storage.filename.rsplit(".", 1)[-1].lower()
    head = storage.stream.read(16)
    storage.stream.seek(0)
    is_webp = head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if not (is_webp or any(head.startswith(sig) for sig in IMAGE_SIGNATURES)):
        raise ValueError("Файл не похож на изображение PNG, JPEG, GIF или WebP.")
    filename = f"{uuid4().hex}.{ext}"
    storage.save(os.path.join(current_app.config["UPLOAD_FOLDER"], filename))
    return filename


def _option_rows_from_request():
    """Строки вариантов из формы: [{'id', 'text', 'correct'}]. Пустые строки отбрасываются."""
    ids = request.form.getlist("option_id")
    texts = request.form.getlist("option_text")
    correct = set(request.form.getlist("option_correct"))
    rows = []
    for index, (option_id, text) in enumerate(zip_longest(ids, texts, fillvalue="")):
        text = text.strip()
        if text:
            rows.append({"id": option_id, "text": text[:1000], "correct": str(index) in correct})
    return rows


def _validate_question(form, rows):
    errors = []
    kind = form.type.data
    if kind in ("single", "multiple"):
        correct_count = sum(r["correct"] for r in rows)
        if len(rows) < 2:
            errors.append("Добавьте хотя бы два варианта ответа.")
        if kind == "single" and correct_count != 1:
            errors.append("Для вопроса с одним вариантом отметьте ровно один правильный ответ.")
        if kind == "multiple" and correct_count < 1:
            errors.append("Отметьте хотя бы один правильный вариант.")
    elif kind == "numeric":
        try:
            parse_number(form.numeric_answer.data)
        except (TypeError, ValueError):
            errors.append("Укажите правильный ответ числом (можно через запятую: 0,5).")
        if (form.tolerance.data or "").strip():
            try:
                if parse_number(form.tolerance.data) < 0:
                    errors.append("Погрешность не может быть отрицательной.")
            except ValueError:
                errors.append("Погрешность должна быть числом.")
    elif kind == "text":
        if not [s for s in (form.text_answers.data or "").splitlines() if s.strip()]:
            errors.append("Укажите хотя бы один допустимый ответ.")
    return errors


def _apply_question(form, question, rows):
    question.type = form.type.data
    question.text = form.text.data.strip()
    question.points = form.points.data if form.points.data is not None else 1
    if question.type in ("single", "multiple"):
        existing = {str(o.id): o for o in question.options}
        options = []
        for position, row in enumerate(rows):
            option = existing.pop(row["id"], None) or Option()
            option.text = row["text"]
            option.is_correct = row["correct"]
            option.position = position
            options.append(option)
        question.options = options
    else:
        question.options = []
    if question.type == "numeric":
        question.numeric_answer = parse_number(form.numeric_answer.data)
        tolerance = (form.tolerance.data or "").strip()
        question.tolerance = parse_number(tolerance) if tolerance else 0
        question.tolerance_type = form.tolerance_type.data
    else:
        question.numeric_answer = None
        question.tolerance = 0
    question.text_answers = (form.text_answers.data or "").strip() if question.type == "text" else None


def _question_form_view(test, question):
    form = QuestionForm(obj=question)
    if request.method == "GET":
        if question is not None:
            form.numeric_answer.data = "" if question.numeric_answer is None else str(question.numeric_answer)
            form.tolerance.data = str(question.tolerance or 0)
            rows = [{"id": str(o.id), "text": o.text, "correct": o.is_correct} for o in question.options]
        else:
            rows = []
    else:
        rows = _option_rows_from_request()

    if form.validate_on_submit():
        errors = _validate_question(form, rows)
        new_image = None
        if not errors:
            try:
                new_image = _save_image(form.image.data)
            except ValueError as error:
                errors.append(str(error))
        if not errors:
            is_new = question is None
            if is_new:
                question = Question(test=test, position=len(test.questions))
                db.session.add(question)
            if new_image or form.remove_image.data:
                _remove_image_file(question.image_filename)
                question.image_filename = new_image
            _apply_question(form, question, rows)
            db.session.commit()
            flash("Вопрос сохранён.", "success")
            if is_new and request.form.get("add_another"):
                return redirect(url_for("teacher.question_new", test_id=test.id))
            return redirect(url_for("teacher.test_detail", test_id=test.id) + f"#q{question.id}")
        for error in errors:
            flash(error, "danger")

    while len(rows) < 4:
        rows.append({"id": "", "text": "", "correct": False})
    return render_template(
        "teacher/question_form.html", form=form, test=test, question=question, rows=rows
    )


@bp.route("/tests/<int:test_id>/questions/new", methods=["GET", "POST"])
def question_new(test_id):
    return _question_form_view(_get_test(test_id), None)


@bp.route("/questions/<int:question_id>/edit", methods=["GET", "POST"])
def question_edit(question_id):
    question = _get_question(question_id)
    return _question_form_view(question.test, question)


@bp.route("/questions/<int:question_id>/delete", methods=["POST"])
def question_delete(question_id):
    question = _get_question(question_id)
    test = question.test
    _remove_image_file(question.image_filename)
    db.session.delete(question)
    db.session.flush()
    for position, item in enumerate(sorted(test.questions, key=lambda q: q.position)):
        item.position = position
    db.session.commit()
    flash("Вопрос удалён.", "info")
    return redirect(url_for("teacher.test_detail", test_id=test.id))


@bp.route("/questions/<int:question_id>/move/<direction>", methods=["POST"])
def question_move(question_id, direction):
    question = _get_question(question_id)
    items = sorted(question.test.questions, key=lambda q: q.position)
    index = items.index(question)
    target = index - 1 if direction == "up" else index + 1
    if 0 <= target < len(items):
        items[index], items[target] = items[target], items[index]
        for position, item in enumerate(items):
            item.position = position
        db.session.commit()
    return redirect(url_for("teacher.test_detail", test_id=question.test_id) + f"#q{question.id}")
