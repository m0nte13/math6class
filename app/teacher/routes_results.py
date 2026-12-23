"""Кабинет учителя: результаты, разбор попыток, статистика, экспорт."""
from datetime import datetime, timedelta

from flask import Response, abort, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import case, func

from ..export import to_csv, to_xlsx
from ..extensions import db
from ..models import Attempt, Group, Test, User
from ..services import close_expired_attempts
from ..utils import grade_for, local_to_utc, normalize_class, utcnow
from . import bp

SORT_COLUMNS = {
    "nickname": User.nickname_key,
    "class": User.school_class,
    "test": Test.title,
    "score": Attempt.score,
    "percent": case((Attempt.max_score > 0, Attempt.score / Attempt.max_score), else_=0),
    "duration": func.julianday(Attempt.finished_at) - func.julianday(Attempt.started_at),
    "date": Attempt.started_at,
    "tabs": Attempt.tab_switches,
}


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _filtered_attempts(args):
    """Запрос попыток с фильтрами и сортировкой из параметров URL."""
    query = Attempt.query.join(User, Attempt.user_id == User.id).join(Test, Attempt.test_id == Test.id)

    status = args.get("status", "done")
    if status == "done":
        query = query.filter(Attempt.status != Attempt.STATUS_IN_PROGRESS)
    elif status in Attempt.STATUS_LABELS:
        query = query.filter(Attempt.status == status)

    test_id = args.get("test_id", type=int)
    if test_id:
        query = query.filter(Attempt.test_id == test_id)
    subject = args.get("subject")
    if subject in Test.SUBJECTS:
        query = query.filter(Test.subject == subject)
    school_class = normalize_class(args.get("class", ""))
    if school_class:
        if school_class.isdigit():
            # «9» — вся параллель: 9, 9А, 9Б…, но не 19
            query = query.filter(
                (User.school_class == school_class) | User.school_class.op("GLOB")(f"{school_class}[^0-9]*")
            )
        else:
            query = query.filter(User.school_class == school_class)
    group_id = args.get("group_id", type=int)
    if group_id:
        query = query.filter(User.groups.any(Group.id == group_id))
    nickname = (args.get("nickname") or "").strip().casefold()
    if nickname:
        query = query.filter(User.nickname_key.contains(nickname, autoescape=True))
    date_from = _parse_date(args.get("date_from"))
    if date_from:
        query = query.filter(Attempt.started_at >= local_to_utc(date_from))
    date_to = _parse_date(args.get("date_to"))
    if date_to:
        query = query.filter(Attempt.started_at < local_to_utc(date_to + timedelta(days=1)))

    sort = args.get("sort", "date")
    column = SORT_COLUMNS.get(sort, SORT_COLUMNS["date"])
    direction = args.get("dir", "desc")
    query = query.order_by(column.asc() if direction == "asc" else column.desc(), Attempt.id.desc())
    return query


def _filter_choices():
    return {
        "tests": Test.query.order_by(Test.title).all(),
        "groups": Group.query.order_by(Group.name).all(),
        "statuses": Attempt.STATUS_LABELS,
        "subjects": Test.SUBJECTS,
    }


@bp.route("/results")
def results():
    close_expired_attempts()
    page = request.args.get("page", 1, type=int)
    pagination = _filtered_attempts(request.args).paginate(
        page=page,
        per_page=current_app.config["RESULTS_PER_PAGE"],
        error_out=False,
    )
    return render_template(
        "teacher/results.html",
        pagination=pagination,
        sort=request.args.get("sort", "date"),
        direction=request.args.get("dir", "desc"),
        **_filter_choices(),
    )


@bp.route("/results/export.<fmt>")
def results_export(fmt):
    close_expired_attempts()
    attempts = _filtered_attempts(request.args).all()
    stamp = utcnow().strftime("%Y%m%d_%H%M")
    if fmt == "xlsx":
        return Response(
            to_xlsx(attempts),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=results_{stamp}.xlsx"},
        )
    if fmt == "csv":
        return Response(
            to_csv(attempts),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename=results_{stamp}.csv"},
        )
    abort(404)


@bp.route("/attempts/<int:attempt_id>")
def attempt_detail(attempt_id):
    attempt = db.session.get(Attempt, attempt_id)
    if attempt is None:
        abort(404)
    answers = attempt.answers_by_question()
    rows = []
    for question in attempt.ordered_questions():
        answer = answers.get(question.id)
        value = answer.get_value() if answer else None
        chosen = set(value if isinstance(value, list) else [value]) if question.has_options else set()
        rows.append({
            "question": question,
            "options": attempt.ordered_options(question),
            "value": value,
            "chosen": chosen,
            "correct": bool(answer and answer.is_correct),
            "points": answer.points_awarded if answer else 0,
        })
    return render_template("teacher/attempt_detail.html", attempt=attempt, rows=rows)


@bp.route("/attempts/<int:attempt_id>/delete", methods=["POST"])
def attempt_delete(attempt_id):
    attempt = db.session.get(Attempt, attempt_id)
    if attempt is None:
        abort(404)
    test_id = attempt.test_id
    db.session.delete(attempt)
    db.session.commit()
    flash("Попытка аннулирована: ученик сможет пройти тест ещё раз.", "info")
    return redirect(url_for("teacher.results", test_id=test_id))


@bp.route("/tests/<int:test_id>/stats")
def test_stats(test_id):
    test = db.session.get(Test, test_id)
    if test is None:
        abort(404)
    close_expired_attempts()
    best_only = request.args.get("best") == "1"
    attempts = [a for a in test.attempts if a.is_finished]
    if best_only:
        best = {}
        for a in attempts:
            if a.user_id not in best or a.percent > best[a.user_id].percent:
                best[a.user_id] = a
        attempts = list(best.values())

    total = len(attempts)
    summary = None
    grades = {5: 0, 4: 0, 3: 0, 2: 0}
    questions = []
    if total:
        for a in attempts:
            grades[grade_for(a.percent)] += 1
        durations = [a.duration_seconds for a in attempts if a.duration_seconds is not None]
        summary = {
            "count": total,
            "students": len({a.user_id for a in attempts}),
            "avg_score": sum(a.score for a in attempts) / total,
            "avg_percent": round(sum(a.percent for a in attempts) / total, 1),
            "max_percent": max(a.percent for a in attempts),
            "min_percent": min(a.percent for a in attempts),
            "avg_duration": sum(durations) / len(durations) if durations else None,
            "avg_tabs": round(sum(a.tab_switches for a in attempts) / total, 1),
        }
        answer_maps = [a.answers_by_question() for a in attempts]
        for question in test.questions:
            correct = answered = 0
            option_counts = {o.id: 0 for o in question.options}
            for answers in answer_maps:
                answer = answers.get(question.id)
                if answer is None:
                    continue
                value = answer.get_value()
                if value not in (None, "", []):
                    answered += 1
                if answer.is_correct:
                    correct += 1
                for option_id in value if isinstance(value, list) else [value]:
                    if option_id in option_counts:
                        option_counts[option_id] += 1
            questions.append({
                "question": question,
                "correct": correct,
                "answered": answered,
                "skipped": total - answered,
                "error_percent": round((total - correct) / total * 100, 1),
                "option_counts": option_counts,
            })
    return render_template(
        "teacher/stats.html",
        test=test,
        summary=summary,
        grades=grades,
        questions=questions,
        total=total,
        best_only=best_only,
    )
