from app.utility.other import repolish
from PyQt6 import QtCore
from PyQt6.QtWidgets import QLabel


class Label(QLabel):
    def __init__(self, text: str, name: str | None = None):
        super().__init__(text)

        if not name is None:
            self.setObjectName(name)

    def align(self, a0: QtCore.Qt.AlignmentFlag) -> 'Label':
        super().setAlignment(a0)
        return self

    def warning(self, message: str = "", ok: bool = False):
        self.setProperty("warn", "no" if ok else "yes")
        if not ok: self.setText(message)
        repolish(self)