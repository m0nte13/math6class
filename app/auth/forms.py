import re

from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField
from wtforms.validators import DataRequired, Length, Regexp

# Аккаунты учеников создаёт только учитель (см. teacher/forms.py).
# Никнейм ученика — русскими буквами (можно цифры, пробел и дефис: «Петров Иван», «Маша-2»)
# или код класса с номером: «6Б-07»
NICKNAME_RE = r"^\s*(?:[А-Яа-яЁё][А-Яа-яЁё0-9 \-]*|\d{1,2}\s*[А-Яа-яЁё]?\s*-\s*\d{1,3})\s*$"
NICKNAME_MESSAGE = "Русские буквы (можно цифры, пробел и дефис) или код вида 6Б-07"
# Строка списка класса «Фамилия Имя»
NAME_RE = r"^\s*[А-Яа-яЁё][А-Яа-яЁё0-9 \-]*\s*$"
CLASS_RE = r"^\s*\d{1,2}\s*-?\s*[A-Za-zА-Яа-яЁё]?\s*$"


class TeacherLoginForm(FlaskForm):
    password = PasswordField("Пароль", validators=[DataRequired("Введите пароль"), Length(max=128)])


class StudentDetailsForm(FlaskForm):
    surname = StringField("Фамилия", validators=[DataRequired(), Length(max=40)])
    first_name = StringField("Имя", validators=[DataRequired(), Length(max=40)])
    school_class = StringField("Класс", validators=[
        DataRequired("Укажите класс"),
        Length(max=10),
        Regexp(r"\s*(?:[1-9]|1[01])(?:\s*-?\s*[А-Яа-яЁё])?\s*\Z",
               message="Укажите класс от 1 до 11. Буква класса должна быть русской."),
    ])

    def validate(self, extra_validators=None):
        valid = super().validate(extra_validators)
        for field in (self.surname, self.first_name):
            field.data = (field.data or "").strip()
            if not re.fullmatch(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*", field.data):
                field.errors = ["Введите только русские буквы. В двойном имени или фамилии можно использовать дефис."]
                valid = False
        if valid and len(self.full_name) > 40:
            self.first_name.errors.append("Фамилия и имя вместе должны занимать не более 40 символов.")
            valid = False
        return valid

    @property
    def full_name(self):
        return f"{self.surname.data} {self.first_name.data}"
