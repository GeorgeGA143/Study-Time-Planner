from random import choice, randint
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
    alphabet = [
        '!', '"', '#', '$', '%', '&', "'", '(', ')', '*', '+',
        ',', '-', '.', '/', '0', '1', '2', '3', '4', '5', '6',
        '7', '8', '9', ':', ';', '<', '=', '>', '?', '@', 'A',
        'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L',
        'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W',
        'X', 'Y', 'Z', '[', '\\', ']', '^', '_', '`', 'a', 'b',
        'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm',
        'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v', 'w', 'x',
        'y', 'z', '{', '|', '}', '~'
    ]
    result = ""
    for _ in range(randint(8, 30)):
        result += choice(alphabet)

    return result