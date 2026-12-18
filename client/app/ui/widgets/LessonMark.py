from datetime import datetime

from app.managers.theme_manager import Theme
from app.utility.other import get_day_index
from app.utility.time import _get_current_time, can_mark_lesson_now, lesson_time_range
from PyQt6.QtCore import QSize, QTimer, pyqtSignal

from .minor.Button import Button, color_property


class Mark(Button):
    markRequested = pyqtSignal()

    pendingColor = color_property("pending")
    markedColor = color_property("marked")
    unmarkedColor = color_property("unmarked")

    def __init__(
        self, from_time: str, to_time: str, marked: bool = False,
        enabled: bool = True, day_of_week: str = "monday",
    ) -> None:
        super().__init__(name="lesson-mark")
        self._state = "pending"
        self._from_time = from_time
        self._to_time = to_time
        self._day_of_week = day_of_week
        self._marked = bool(marked)
        self._marking_enabled = enabled

        self.setFlat(True)
        self.setIconSize(QSize(24, 24))
        self.setFixedSize(36, 36)
        self.clicked.connect(self._on_clicked)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(30_000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refresh_timer.start()
        self.refresh()

    def set_marked(self, *_args) -> None:
        if not self._can_be_marked_now():
            return
        self._marked = True
        self.refresh()

    def _on_clicked(self, _checked: bool = False) -> None:
        if not self._can_be_marked_now():
            self.refresh()
            return
        self.markRequested.emit()

    def set_lesson_time(
        self, from_time: str, to_time: str, day_of_week: str,
        marked: bool,
    ) -> None:
        self._from_time = from_time
        self._to_time = to_time
        self._day_of_week = day_of_week
        self._marked = bool(marked)
        self.refresh()

    def set_marking_enabled(self, enabled: bool) -> None:
        self._marking_enabled = enabled
        self.refresh()

    def _color_keys(self) -> list[str]:
        return [self._state, "normal"]  # disabled/hover не влияют

    def _show_state(self, state: str, icon: str, tip: str, enabled: bool):
        self._state = state
        Theme.implant(icon, self)
        self._refresh_icon()
        self.setToolTip(tip)
        self.blockSignals(not enabled)

    def refresh(self) -> None:
        try:
            start, end = self._lesson_range()
        except (AttributeError, TypeError, ValueError):
            self.hide()
            return

        now = _get_current_time()
        is_day = now.weekday() == get_day_index(self._day_of_week)
        if not self._marking_enabled or not is_day or now < start:
            self.hide()
            self.blockSignals(True)
            return

        self.setVisible(True)
        if self._marked:
            self._show_state("marked", "marked", "Занятие отмечено", False)
        elif now <= end:
            self._show_state("pending", "pending", "Отметить занятие", True)
        else:
            self._show_state("unmarked", "unmarked", "Занятие не отмечено", False)

    def _can_be_marked_now(self) -> bool:
        return self._marking_enabled and can_mark_lesson_now(
            self._day_of_week,
            self._from_time,
            self._to_time,
        )

    def _lesson_range(self) -> tuple[datetime, datetime]:
        return lesson_time_range(
            self._day_of_week, self._from_time, self._to_time
        )
