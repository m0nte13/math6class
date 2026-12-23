"""Экспорт результатов в .xlsx и .csv."""
import csv
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .utils import format_dt, format_duration, grade_for

HEADERS = [
    "Никнейм", "Класс", "Тест", "Предмет", "Балл", "Максимум", "Процент", "Оценка",
    "Затраченное время", "Дата начала", "Статус", "Уходы со вкладки",
]


def result_rows(attempts):
    for a in attempts:
        yield [
            a.user.nickname,
            a.user.school_class,
            a.test.title,
            a.test.subject_label,
            a.score,
            a.max_score,
            a.percent,
            grade_for(a.percent) if a.is_finished else "",
            format_duration(a.duration_seconds) if a.duration_seconds is not None else "",
            format_dt(a.started_at),
            a.status_label,
            a.tab_switches,
        ]


def to_xlsx(attempts):
    wb = Workbook()
    ws = wb.active
    ws.title = "Результаты"
    ws.append(HEADERS)
    header_fill = PatternFill("solid", fgColor="C07A4C")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in result_rows(attempts):
        ws.append(row)
    widths = [18, 8, 36, 12, 8, 10, 10, 8, 18, 18, 16, 12]
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def to_csv(attempts):
    # Точка с запятой и BOM — чтобы русский Excel открыл файл без «кракозябр»
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(HEADERS)
    for row in result_rows(attempts):
        writer.writerow([str(v).replace(".", ",") if isinstance(v, float) else v for v in row])
    return ("﻿" + buffer.getvalue()).encode("utf-8")
