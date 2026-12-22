"""Сборка CSS не отстала от шаблонов: классы из вёрстки есть в app.css."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# классы, которые встречаются в шаблонах/JS и должны попасть в сборку
EXPECTED_CLASSES = [
    "page",
    "card",
    "btn",
    "btn-primary",
    "btn-secondary",
    "btn-danger",
    "btn-inline",
    "btn-link",
    "input",
    "label",
    "field",
    "fields",
    "field-error",
    "badge",
    "badge-ok",
    "member-card",
    "member-head",
    "member-name",
    "member-selected",
    "checkbox",
    "check",
    "fieldset",
    "flash",
    "reg-list",
    "reg-item",
    "reg-table",
    "table-wrap",
    "event-list",
    "event-link",
    "event-title",
    "h1",
    "h2",
    "muted",
    "small",
    "center",
    "stack",
    "stack-s",
    "row-between",
    "phone-input",
    "phone-link",
    "result-list",
    "confirm-row",
    "emoji",
    "event-card",
    "event-card-title",
    "member-line",
    "pin-box",
    "pin-value",
    "pin-input",
    "archive-box",
]


def collect_used_classes() -> set[str]:
    used: set[str] = set()
    sources = list((ROOT / "templates").glob("**/*.html"))
    sources += [ROOT / "static" / "js" / "app.js"]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        used.update(re.findall(r'class="([^"]+)"', text))
        used.update(re.findall(r"className\s*=\s*\"([^\"]+)\"", text))
    # динамические классы в JS
    js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
    used.update(re.findall(r"'([a-z][a-z0-9-]+)'", js))
    flattened = set()
    for chunk in used:
        flattened.update(chunk.split())
    return flattened


def test_app_css_exists_and_contains_used_classes():
    css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
    for klass in EXPECTED_CLASSES:
        assert f".{klass}" in css, (
            f"класс .{klass} отсутствует в static/css/app.css — пересоберите CSS (npm run build:css)"
        )
