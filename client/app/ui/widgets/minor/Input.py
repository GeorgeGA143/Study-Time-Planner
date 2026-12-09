from collections.abc import Callable

from PyQt6 import QtGui
from PyQt6.QtWidgets import QLineEdit


class Input(QLineEdit):
    def __init__(
        self, text: str = "",
        placeholder: str = "",
        change_handler: Callable[[str], None] = lambda _: None,
        name: str | None = None,
        handler_on_focus_out: bool = False
    ):
        super().__init__(text)

        self.setPlaceholderText(placeholder)
        self.focus_handler = handler_on_focus_out
        self.handler = change_handler

        if callable(change_handler):
            self.textChanged.connect(change_handler)
        if not name is None:
            self.setObjectName(name)

    def focusOutEvent(self, a0: QtGui.QFocusEvent | None, /) -> None:
        if self.focus_handler:
            self.handler(self.text())
        return super().focusOutEvent(a0)
