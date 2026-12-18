from secrets import token_urlsafe
from typing import Any

from PyQt6.QtWidgets import QWidget

from app.core.constants import DAYS


def repolish(widget: QWidget) -> None:
    """Применить QSS после смены dynamic property (у виджета и детей)."""
    for w in (widget, *widget.findChildren(QWidget)):
        style = w.style()
        style.unpolish(w)
        style.polish(w)
        w.update()


def parse_error(error: Any) -> tuple[str, int]:
    if isinstance(error, dict):
        message = error.get("detail") or error.get("message") or str(error)
        try:
            wait = int(error.get("retry_after") or 0)
        except (TypeError, ValueError):
            wait = 0
        return str(message), max(0, wait)
    return str(error), 0


def get_day_index(day: str) -> int:
    for index, (day_key, _) in enumerate(DAYS):
        if day == day_key:
            return index
    return -1


def random_string() -> str:
    return token_urlsafe(18)
