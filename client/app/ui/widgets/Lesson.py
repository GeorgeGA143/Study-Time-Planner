from app.core.constants import WEEK_PARITY
from app.database.dataclasses import Lesson
from app.ui.widgets.LessonMark import Mark
from app.ui.widgets.TimeRangeInput import TimeRangeInput
from app.utility.other import repolish
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QFrame, QSizePolicy, QStyledItemDelegate

from .BookmarkInput import BookmarkInput
from .minor import Button, Frame, HBox, VBox


class LessonWidget(QFrame):
    markSignal = pyqtSignal(str)
    fieldChange = pyqtSignal(str, str)
    fieldEdited = pyqtSignal(str, str, str)
    deleteRequested = pyqtSignal(str)

    def __init__(self, data, editable: bool = False, show_mark: bool = False):
        super().__init__()
        self._id = data.id

        self.lesson_name = BookmarkInput(
            self, "subject", data.subject, "lesson", (500, 600))
        self.classroom = BookmarkInput(
            self, "classroom", data.classroom, "classroom", (100, 270), True)
        self.teacher = BookmarkInput(
            self, "teacher", data.teacher, "teacher", (500, 500))
        self.parity = QComboBox()
        self.parity.setObjectName("lesson-parity")
        self.parity.setItemDelegate(QStyledItemDelegate())

        self.mark = Mark(
            data.from_time,
            data.to_time,
            marked=data.marked,
            enabled=show_mark,
            day_of_week=data.day_of_week,
        )
        self.mark.markRequested.connect(self._on_mark_clicked)
        self.time = TimeRangeInput(self, data.from_time, data.to_time)
        self.delete_button = Button("Удалить", lambda _: self.deleteRequested.emit(self._id), "lesson-delete")
        self.delete_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self.parity.addItems(pair[1] for pair in WEEK_PARITY)
        self._set_parity(data.week_parity)
        self.parity.currentIndexChanged.connect(self._on_parity_changed)

        self.set_editable(editable)

        VBox(
            HBox(self.lesson_name, HBox(self.classroom, self.mark, stretches=[1, 1]), stretches=[0, (5, 0)]),
            Frame(shape="HLine", name="divider"),
            HBox(self.teacher, self.parity, self.time, stretches=[0, (1, 0), 0]),
            self.delete_button,
            stretches=[10, 1, 10, (9, 2)],
            parent=self
        ).padding(20, 20, 20, 20)

        self.fieldChange.connect(lambda f, v: self.fieldEdited.emit(self._id, f, v))

    def _on_mark_clicked(self) -> None:
        self.markSignal.emit(self._id)

    def _on_parity_changed(self, index: int) -> None:
        if index >= 0:
            self.fieldChange.emit("week_parity", WEEK_PARITY[index][0])

    def _set_parity(self, value: str) -> None:
        index = next(
            (i for i, (key, _) in enumerate(WEEK_PARITY) if key == value),
            -1,
        )
        self.parity.blockSignals(True)
        self.parity.setCurrentIndex(index)
        self.parity.blockSignals(False)

    def update_data(self, new_data: Lesson | None):
        if new_data is None:
            self.setHidden(True)
            return
        else:
            self.setHidden(False)

        self._id = new_data.id

        self.lesson_name.replace(new_data.subject)
        self.classroom.replace(new_data.classroom)
        self.teacher.replace(new_data.teacher)
        self._set_parity(new_data.week_parity)
        self.time.replace(new_data.from_time, new_data.to_time)
        self.mark.set_lesson_time(
            new_data.from_time,
            new_data.to_time,
            new_data.day_of_week,
            new_data.marked,
        )

    def set_marking_enabled(self, enabled: bool) -> None:
        self.mark.set_marking_enabled(enabled)

    @property
    def lession_name(self):
        return self.lesson_name

    def set_editable(self, mode: bool):
        self.setProperty("editing", "yes" if mode else "no")
        self.delete_button.setVisible(mode)
        self.parity.setVisible(mode)
        reverse = not mode
        self.lesson_name.setReadOnly(reverse)
        self.classroom.setReadOnly(reverse)
        self.teacher.setReadOnly(reverse)
        self.time.setReadOnly(reverse)
        repolish(self)
