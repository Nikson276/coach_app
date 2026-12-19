"""Экспорт списка участников: xlsx (openpyxl) и текстовый список для чата."""

from __future__ import annotations

import io
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from models import Event

# строка объединённых данных заявки (собирается в routers/admin.py)
# {full_name, age, weight, height_size, birth_date, belt_kyu, comment,
#  phone, source, updated_at}


def _columns(event: Event) -> list[tuple[str, str]]:
    """(ключ, заголовок) — только поля, включённые тренером, плюс всегда нужные."""
    columns: list[tuple[str, str]] = [("full_name", "ФИО")]
    if event.req_club:
        columns.append(("club", "Клуб"))
    if event.req_coach:
        columns.append(("coach", "Тренер"))
    if event.req_city:
        columns.append(("city", "Город"))
    if event.req_birth_date:
        columns.append(("birth_date", "Год рождения"))
    if event.req_age:
        columns.append(("age", "Возраст"))
    if event.req_weight:
        columns.append(("weight", "Вес, кг"))
    if event.req_height_size:
        columns.append(("height_size", "Рост / размер"))
    if event.req_belt:
        columns.append(("belt_kyu", "Кю / пояс"))
    if event.req_comment:
        columns.append(("comment", "Примечание"))
    columns.append(("phone", "Телефон родителя"))
    columns.append(("source", "Источник"))
    return columns


SOURCE_LABELS = {"telegram": "Telegram", "web": "Сайт"}


def _source_label(source: Optional[str]) -> str:
    return SOURCE_LABELS.get(source or "", source or "")


def build_xlsx(event: Event, rows: list[dict]) -> bytes:
    """Таблица .xlsx: шапка только из включённых полей + телефон родителя."""
    columns = _columns(event)
    wb = Workbook()
    ws = wb.active
    ws.title = "Участники"

    bold = Font(bold=True)
    ws.append(["№"] + [title for _key, title in columns])
    for cell in ws[1]:
        cell.font = bold

    for number, row in enumerate(rows, start=1):
        values: list = [number]
        for key, _title in columns:
            value = row.get(key)
            if key == "source":
                value = _source_label(value)
            elif key == "weight" and value:
                # число, если получается — чтобы в Excel работали сортировка и сумма
                try:
                    value = float(str(value).replace(",", "."))
                except ValueError:
                    pass
            values.append(value if value not in (None, "") else "")
        ws.append(values)

    widths = {"full_name": 32, "phone": 20, "source": 12, "comment": 30}
    ws.column_dimensions[get_column_letter(1)].width = 6  # №
    for idx, (key, _title) in enumerate(columns, start=2):
        letter = get_column_letter(idx)
        ws.column_dimensions[letter].width = widths.get(key, 16)
    ws.freeze_panes = "A2"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _plural_years(age: str) -> str:
    """'10' -> '10 лет', '1' -> '1 год', '2' -> '2 года'."""
    try:
        number = int(age)
    except (TypeError, ValueError):
        return f"{age} лет"
    if number % 100 in (11, 12, 13, 14):
        word = "лет"
    elif number % 10 == 1:
        word = "год"
    elif number % 10 in (2, 3, 4):
        word = "года"
    else:
        word = "лет"
    return f"{number} {word}"


def build_chat_list(event: Event, rows: list[dict]) -> str:
    """Нумерованный список в привычном тренеру формате.

    Пример: `1. Калашонок Андрей 10 лет, 29,5 кг.` — части собираются
    по включённым флагам события.
    """
    lines: list[str] = []
    for number, row in enumerate(rows, start=1):
        parts: list[str] = []
        if event.req_club and row.get("club"):
            parts.append(str(row["club"]))
        if event.req_coach and row.get("coach"):
            parts.append(f"тренер {row['coach']}")
        if event.req_city and row.get("city"):
            parts.append(str(row["city"]))
        if event.req_age and row.get("age"):
            parts.append(_plural_years(str(row["age"])))
        if event.req_weight and row.get("weight"):
            parts.append(f"{row['weight']} кг")
        if event.req_height_size and row.get("height_size"):
            parts.append(f"рост/размер {row['height_size']}")
        if event.req_belt and row.get("belt_kyu"):
            parts.append(str(row["belt_kyu"]))
        if event.req_birth_date and row.get("birth_date"):
            parts.append(str(row["birth_date"]))
        line = f"{number}. {row.get('full_name', '')}"
        if parts:
            line += " " + ", ".join(parts)
        if event.req_comment and row.get("comment"):
            line += f" ({row['comment']})"
        lines.append(line)
    return "\n".join(lines)
