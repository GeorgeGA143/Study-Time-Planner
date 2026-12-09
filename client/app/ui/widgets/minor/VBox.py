from itertools import zip_longest

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLayout, QVBoxLayout, QWidget


class VBox(QVBoxLayout):
    def __init__(
        self, *objects: QWidget | QLayout,
        parent: QWidget | None = None,
        stretches: list[int | tuple[int, ...]] | None = None,
        name: str | None = None
    ):
        super().__init__(parent)
        stretches = stretches or []

        for obj, stretch_info in zip_longest(objects, stretches, fillvalue=0):
            if obj is None:
                break

            if isinstance(stretch_info, tuple):
                extra_stretches = stretch_info[:-1]
                main_stretch = stretch_info[-1] if stretch_info else 0
            else:
                extra_stretches = ()
                main_stretch = stretch_info

            for extra in extra_stretches:
                self.addStretch(extra)

            if isinstance(obj, QWidget):
                self.addWidget(obj, stretch=main_stretch)
            elif isinstance(obj, QLayout):
                self.addLayout(obj, stretch=main_stretch)
            else:
                pass

        length = len(stretches)
        if length > len(objects):
            last_stretch = stretches[length-1]
            self.addStretch(last_stretch if isinstance(last_stretch, int) else 0)

        if not name is None: self.setObjectName(name)

    def align(self, align: Qt.AlignmentFlag):
        self.setAlignment(align)
        return self

    def padding(self, left: int, top: int, right: int, bottom: int):
        self.setContentsMargins(left, top, right, bottom)
        return self