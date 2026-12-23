from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import (
    BooleanField,
    DateTimeLocalField,
    FloatField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional, Regexp, ValidationError

from ..auth.forms import CLASS_RE, NICKNAME_MESSAGE, NICKNAME_RE
from ..models import Question, Test

IMAGE_EXTENSIONS = ["png", "jpg", "jpeg", "gif", "webp"]
DT_FORMAT = "%Y-%m-%dT%H:%M"


class TestForm(FlaskForm):
    title = StringField("Название", validators=[DataRequired("Введите название"), Length(max=200)])
    description = TextAreaField("Описание для учеников", validators=[Optional(), Length(max=2000)])
    subject = SelectField("Предмет", choices=list(Test.SUBJECTS.items()))
    target_class = StringField(
        "Класс",
        validators=[Optional(), Regexp(CLASS_RE, message="Например: 9 (вся параллель) или 9А")],
        description="«9» — все девятые классы, «9А» — только 9А. Пусто — без привязки к классу.",
    )
    group_id = SelectField("Группа", coerce=int, default=0)
    time_limit = IntegerField(
        "Время, минут", validators=[Optional(), NumberRange(1, 600, "От 1 до 600 минут")],
        description="Пусто — без ограничения времени.",
    )
    max_attempts = IntegerField(
        "Количество попыток", default=1, validators=[NumberRange(0, 100, "От 0 до 100")],
        description="0 — без ограничения.",
    )
    opens_at = DateTimeLocalField("Открывается", format=DT_FORMAT, validators=[Optional()])
    closes_at = DateTimeLocalField("Закрывается", format=DT_FORMAT, validators=[Optional()])
    shuffle_questions = BooleanField("Перемешивать вопросы")
    shuffle_options = BooleanField("Перемешивать варианты ответов")
    show_answers = BooleanField("Показывать правильные ответы после сдачи")
    is_published = BooleanField("Опубликован (виден ученикам)")
    submit = SubmitField("Сохранить")

    def validate_closes_at(self, field):
        if field.data and self.opens_at.data and field.data <= self.opens_at.data:
            raise ValidationError("Дата закрытия должна быть позже даты открытия")


class QuestionForm(FlaskForm):
    """Варианты ответа (option_*) передаются списками и разбираются в маршруте."""

    type = SelectField("Тип вопроса", choices=list(Question.TYPES.items()))
    text = TextAreaField(
        "Текст вопроса", validators=[DataRequired("Введите текст вопроса"), Length(max=5000)],
        description="Формулы LaTeX: в одинарных знаках доллара — внутри строки, в двойных — отдельной строкой.",
    )
    points = FloatField("Баллы", default=1, validators=[NumberRange(0, 100, "От 0 до 100")])
    image = FileField("Картинка", validators=[FileAllowed(IMAGE_EXTENSIONS, "Только изображения")])
    remove_image = BooleanField("Удалить текущую картинку")
    numeric_answer = StringField("Правильный ответ (число)", validators=[Optional(), Length(max=50)])
    tolerance = StringField("Допустимая погрешность", validators=[Optional(), Length(max=50)])
    tolerance_type = SelectField(
        "Тип погрешности", choices=[("abs", "Абсолютная (±)"), ("percent", "В процентах (%)")]
    )
    text_answers = TextAreaField(
        "Допустимые ответы",
        validators=[Optional(), Length(max=2000)],
        description="По одному на строку. Регистр и пробелы не учитываются.",
    )
    submit = SubmitField("Сохранить вопрос")


class StudentForm(FlaskForm):
    school_class = StringField(
        "Класс", validators=[DataRequired("Укажите класс"), Regexp(CLASS_RE, message="Например: 9А")]
    )
    submit = SubmitField("Сохранить")


class StudentCreateForm(FlaskForm):
    """Учитель создаёт одного ученика."""

    nickname = StringField(
        "Никнейм",
        validators=[
            DataRequired("Введите никнейм"),
            Length(3, 30, "От 3 до 30 символов"),
            Regexp(NICKNAME_RE, message=NICKNAME_MESSAGE),
        ],
    )
    school_class = StringField(
        "Класс", validators=[DataRequired("Укажите класс"), Regexp(CLASS_RE, message="Например: 6В")]
    )
    password = StringField(
        "Пароль",
        validators=[Optional(), Length(6, 128, "Не короче 6 символов")],
        description="Оставьте пустым — пароль будет придуман автоматически.",
    )
    group_id = SelectField("Добавить в группу", coerce=int, default=0)
    submit = SubmitField("Создать ученика")


class StudentBulkForm(FlaskForm):
    """Учитель создаёт сразу весь класс: по ученику на строку."""

    school_class = StringField(
        "Класс", validators=[DataRequired("Укажите класс"), Regexp(CLASS_RE, message="Например: 6В")]
    )
    nicknames = TextAreaField(
        "Ученики",
        validators=[DataRequired("Введите хотя бы одного ученика"), Length(max=5000)],
        description="По одному на строку: «Фамилия Имя». Пароли будут придуманы автоматически.",
    )
    login_mode = SelectField(
        "Логин",
        choices=[
            ("code", "Код: 6Б-01, 6Б-02… (фамилии на сайте не хранятся)"),
            ("surname", "Фамилия: «Петров»"),
            ("full", "Фамилия и имя: «Петров Иван»"),
        ],
        default="code",
        description="Код — по порядку списка. Таблицу «код → ученик» сохраните у себя: на сайте её не будет.",
    )
    group_id = SelectField("Добавить в группу", coerce=int, default=0)
    submit = SubmitField("Создать всех")


class GroupForm(FlaskForm):
    name = StringField("Название группы", validators=[DataRequired("Введите название"), Length(max=80)])
    description = StringField("Описание", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Сохранить")
