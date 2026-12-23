"""CLI-команды: flask create-teacher, flask seed-demo, flask backup-db."""
import sqlite3
from contextlib import closing
from pathlib import Path

import click

from .extensions import db
from .models import Group, Option, Question, Test, User
from .utils import utcnow


def register_cli(app):
    @app.cli.command("backup-db")
    def backup_db():
        """Сделать резервную копию базы в instance/backups (хранятся последние N копий)."""
        if db.engine.url.get_backend_name() != "sqlite" or not db.engine.url.database:
            raise click.ClickException("Резервное копирование поддерживается только для файла SQLite.")
        source = Path(db.engine.url.database)
        backups = Path(app.instance_path) / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        target = backups / f"app-{utcnow():%Y%m%d-%H%M%S}.db"
        # backup() корректно копирует базу, даже если сайт в этот момент в неё пишет
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
        copies = sorted(backups.glob("app-*.db"))
        for old in copies[: -app.config["BACKUPS_TO_KEEP"]]:
            old.unlink()
        click.echo(f"Резервная копия сохранена: {target}")

    @app.cli.command("create-teacher")
    @click.option("--nickname", prompt="Никнейм учителя")
    @click.option("--password", prompt="Пароль", hide_input=True, confirmation_prompt="Повторите пароль")
    def create_teacher(nickname, password):
        """Создать аккаунт учителя (или сменить пароль существующему)."""
        if len(password) < 8:
            raise click.ClickException("Пароль учителя должен быть не короче 8 символов.")
        user = User.find_by_nickname(nickname)
        if user and not user.is_teacher:
            raise click.ClickException("Этот никнейм уже занят учеником.")
        if user:
            user.set_password(password)
            click.echo(f"Пароль учителя «{user.nickname}» обновлён.")
        else:
            user = User(role=User.ROLE_TEACHER, school_class="")
            user.set_nickname(nickname)
            user.set_password(password)
            db.session.add(user)
            click.echo(f"Учитель «{nickname}» создан.")
        db.session.commit()

    @app.cli.command("seed-demo")
    def seed_demo():
        """Создать демо-тесты по физике и математике и двух демо-учеников."""
        if Test.query.filter(Test.title.like("Демо:%")).first():
            click.echo("Демо-данные уже есть, пропускаю.")
            return

        group = Group.query.filter_by(name="Олимпиадная группа").first()
        if group is None:
            group = Group(name="Олимпиадная группа", description="Демо-группа для подготовки к олимпиадам")
            db.session.add(group)

        students = []
        for nickname, school_class in (("ivan_demo", "9А"), ("maria_demo", "11Б")):
            user = User.find_by_nickname(nickname)
            if user is None:
                user = User(role=User.ROLE_STUDENT)
                user.set_nickname(nickname)
                user.set_class(school_class)
                user.set_password("demo12345")
                db.session.add(user)
            students.append(user)
        group.members = list({*group.members, *students})

        physics = Test(
            title="Демо: Кинематика и электричество",
            description="Пять вопросов разных типов. Используйте $g = 10\\ \\text{м/с}^2$.",
            subject="physics",
            target_class="9",
            time_limit=15,
            max_attempts=2,
            shuffle_questions=True,
            shuffle_options=True,
            show_answers=True,
            is_published=True,
        )
        _add_questions(physics, [
            dict(type="single", points=1,
                 text="Тело начинает движение из состояния покоя с ускорением $a = 2\\ \\text{м/с}^2$. "
                      "Какой путь оно пройдёт за $t = 3$ с?",
                 options=[("6 м", False), ("9 м", True), ("12 м", False), ("18 м", False)]),
            dict(type="multiple", points=2,
                 text="Какие из перечисленных величин являются векторными?",
                 options=[("Скорость $\\vec v$", True), ("Масса $m$", False), ("Сила $\\vec F$", True),
                          ("Ускорение $\\vec a$", True), ("Время $t$", False)]),
            dict(type="numeric", points=1, numeric_answer=0.225, tolerance=2, tolerance_type="percent",
                 text="К резистору сопротивлением $R = 20$ Ом приложено напряжение $U = 4{,}5$ В. "
                      "Найдите силу тока $I = \\dfrac{U}{R}$ в амперах."),
            dict(type="numeric", points=2, numeric_answer=20, tolerance=0.5, tolerance_type="abs",
                 text="Мяч бросили вертикально вверх со скоростью $v_0 = 20$ м/с. На какую максимальную высоту "
                      "он поднимется? Используйте $h = \\dfrac{v_0^2}{2g}$. Ответ в метрах."),
            dict(type="text", points=1, text_answers="ньютон\nН\nnewton",
                 text="Как называется единица измерения силы в СИ?"),
        ])

        math_test = Test(
            title="Демо: Алгебра и начала анализа",
            description="Проверка базовых навыков. Ответы покажут только учителю.",
            subject="math",
            group=group,
            time_limit=20,
            max_attempts=3,
            shuffle_questions=False,
            shuffle_options=True,
            show_answers=False,
            is_published=True,
        )
        _add_questions(math_test, [
            dict(type="single", points=1, text="Чему равен интеграл $$\\int_0^1 x^2\\,dx\\,?$$",
                 options=[("$\\frac{1}{3}$", True), ("$\\frac{1}{2}$", False), ("$1$", False),
                          ("$\\frac{2}{3}$", False)]),
            dict(type="multiple", points=2, text="Выберите все корни уравнения $x^2 - 5x + 6 = 0$.",
                 options=[("$2$", True), ("$3$", True), ("$-2$", False), ("$-3$", False), ("$6$", False)]),
            dict(type="numeric", points=1, numeric_answer=6, tolerance=0, tolerance_type="abs",
                 text="Вычислите $\\log_2 64$."),
            dict(type="numeric", points=1, numeric_answer=1.4142, tolerance=0.5, tolerance_type="percent",
                 text="Вычислите $\\sqrt{2}$ с точностью до сотых."),
            dict(type="text", points=1, text_answers="медиана",
                 text="Как называется отрезок, соединяющий вершину треугольника с серединой противоположной стороны?"),
        ])

        db.session.add_all([physics, math_test])
        db.session.commit()
        click.echo("Демо-данные созданы.")
        click.echo("Ученики: ivan_demo (9А) и maria_demo (11Б), пароль у обоих: demo12345")
        click.echo("Тест по физике назначен 9 классам, по математике — «Олимпиадной группе».")


def _add_questions(test, items):
    for position, item in enumerate(items):
        options = item.pop("options", [])
        question = Question(position=position, **item)
        for opt_position, (text, correct) in enumerate(options):
            question.options.append(Option(text=text, is_correct=correct, position=opt_position))
        test.questions.append(question)
