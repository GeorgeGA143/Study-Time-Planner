from PyQt6.QtCore import QEvent, QTime
from PyQt6.QtWidgets import QAbstractSpinBox, QFrame, QTimeEdit

from .minor import HBox, Label


class TimeRangeInput(QFrame):
    def __init__(
        self,
        parent_obj,
        from_time: str = "00:00",
        to_time: str = "01:00",
    ) -> None:
        super().__init__()

        self.parent_obj = parent_obj
        self._readonly = False
        self._committed: tuple[str, str] = (from_time, to_time)

        self.from_edit = QTimeEdit()
        self.from_edit.setObjectName("time-from")
        self.from_edit.setMaximumTime(QTime(23, 58))
        self.from_edit.setDisplayFormat("HH:mm")
        self.separator = Label("-", "separator")
        self.to_edit = QTimeEdit()
        self.to_edit.setObjectName("time-to")
        self.to_edit.setMinimumTime(QTime(0, 1))
        self.to_edit.setDisplayFormat("HH:mm")

        self.set_range(from_time, to_time)

        self.setLayout(
            HBox(self.from_edit, self.separator, self.to_edit,
            )#stretches=[1, 1, 1])
        )

        self.from_edit.timeChanged.connect(self._on_from_changed)
        self.to_edit.timeChanged.connect(self._on_to_changed)
        self.from_edit.editingFinished.connect(self._commit)
        self.to_edit.editingFinished.connect(self._commit)

        self.from_edit.setToolTip("Время начала")
        self.to_edit.setToolTip("Время конца")

    def _current(self) -> tuple[str, str]:
        return (
            self.from_edit.time().toString("HH:mm"),
            self.to_edit.time().toString("HH:mm"),
        )

    def _commit(self) -> None:
        """FIX: эмитим оба поля, если автоподстройка сдвинула второе."""
        current = self._current()
        for field, old, new in zip(
            ("from_time", "to_time"), self._committed, current
        ):
            if old != new:
                self.parent_obj.fieldChange.emit(field, new)
        self._committed = current

    def _on_from_changed(self, new_from: QTime):
        if new_from >= self.to_edit.time():
            self.to_edit.blockSignals(True)
            self.to_edit.setTime(
                new_from.addSecs(60) if new_from < QTime(23, 59)
                else QTime(23, 59)
            )
            self.to_edit.blockSignals(False)

    def _on_to_changed(self, new_to: QTime):
        if new_to <= self.from_edit.time():
            self.from_edit.blockSignals(True)
            self.from_edit.setTime(
                new_to.addSecs(-60) if new_to > QTime(0, 0) else QTime(0, 0)
            )
            self.from_edit.blockSignals(False)

    def replace(self, from_time: str, to_time: str):
        self.set_range(from_time, to_time)

    def set_range(self, from_time: str, to_time: str):
        t_from = QTime.fromString(from_time, "HH:mm")
        t_to = QTime.fromString(to_time, "HH:mm")

        if not t_from.isValid():
            t_from = QTime(9, 0)
        if not t_to.isValid():
            t_to = QTime(18, 0)
        if t_from >= t_to:
            t_to = t_from.addSecs(60) if t_from < QTime(23, 59) else QTime(23, 59)

        self.from_edit.blockSignals(True)
        self.to_edit.blockSignals(True)
        self.from_edit.setTime(t_from)
        self.to_edit.setTime(t_to)
        self.from_edit.blockSignals(False)
        self.to_edit.blockSignals(False)
        self._committed = self._current()

    def _sync_buttons(self) -> None:
        show = self.isEnabled() and not self._readonly
        symbol = (
            QAbstractSpinBox.ButtonSymbols.UpDownArrows
            if show
            else QAbstractSpinBox.ButtonSymbols.NoButtons
        )
        self.from_edit.setButtonSymbols(symbol)
        self.to_edit.setButtonSymbols(symbol)

    def setReadOnly(self, readonly: bool):
        self._readonly = readonly
        self.from_edit.setReadOnly(readonly)
        self.to_edit.setReadOnly(readonly)
        self._sync_buttons()

    def changeEvent(self, e: QEvent | None) -> None:
        # FIX: setEnabled не виртуальный, ловим через событие
        if e is not None and e.type() == QEvent.Type.EnabledChange:
            self._sync_buttons()
        super().changeEvent(e)
