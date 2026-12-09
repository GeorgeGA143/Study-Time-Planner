from app.database.dataclasses import Lesson
from app.managers.theme_manager import Theme
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QScrollArea, QWidget

from .Lesson import LessonWidget
from .minor import Button, Label, VBox


class DayWidget(QFrame):
    lessonMarked = pyqtSignal(str)
    lessonFieldEdited = pyqtSignal(str, str, str)
    lessonDeleteRequest = pyqtSignal(str)
    lessonAddRequest = pyqtSignal()

    def __init__(self, allow_edit: bool = False, mark: bool = False) -> None:
        super().__init__()
        self.setObjectName("HIDE")

        self.show_mark = mark
        self._allow_edit = allow_edit
        self.edit_mode = False

        self.lesson_list = QWidget()
        self.lesson_layout = VBox(parent=self.lesson_list).align(Qt.AlignmentFlag.AlignTop).padding(0, 0, 0, 0)
        self.no_lesson_plate = QWidget()
        self.add_lesson_button = Button("", self._add_lesson, "big-add")
        Theme.implant("add", self.add_lesson_button)
        self.add_lesson_button.setIconSize(QSize(36, 36))

        self.control_panel = Button("Режим редактирования", name="lesson-edit")
        Theme.implant("edit-off", self.control_panel)
        self.control_panel.setCheckable(True)
        self.control_panel.toggled.connect(self._switch_to_edit_mode)

        VBox(
            Label("На этот день нет занятий", "nolessons"),
            parent=self.no_lesson_plate
        ).align(Qt.AlignmentFlag.AlignCenter)
        self.add_lesson_button.setVisible(False)

        temp = QWidget()
        temp.setObjectName("lessons")

        self.lesson_container = VBox(
            self.control_panel,
            self.lesson_list,
            self.no_lesson_plate,
            self.add_lesson_button,
            parent=temp,
            stretches=[0, 0, 0, 0, 1],
        ).align(Qt.AlignmentFlag.AlignTop).padding(10, 0, 10, 0)

        to_place_in = QScrollArea()
        to_place_in.setObjectName("HIDE")
        to_place_in.setWidget(temp)
        to_place_in.setWidgetResizable(True)
        to_place_in.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        VBox(to_place_in, parent=self).padding(0, 0, 0, 0)

    def update_data(self, data: list[Lesson] | None) -> None:
        if not data:
            self.lesson_list.setVisible(False)
            self.no_lesson_plate.setVisible(True)
            self.add_lesson_button.setVisible(self._allow_edit and self.edit_mode)
            return

        self.lesson_list.setVisible(True)
        self.no_lesson_plate.setVisible(False)
        self.add_lesson_button.setVisible(self._allow_edit and self.edit_mode)

        old_len = self.lesson_layout.count()
        new_len = len(data)
        editing = self._allow_edit and self.edit_mode

        for i in range(min(old_len, new_len)):
            widget = self.lesson_layout.itemAt(i).widget()
            if widget is not None:
                widget.update_data(data[i])
                widget.set_marking_enabled(self.show_mark)
                widget.set_editable(editing)

        if new_len > old_len:
            for i in range(old_len, new_len):
                lesson = LessonWidget(
                    data[i], editable=editing, show_mark=self.show_mark
                )
                lesson.markSignal.connect(lambda id: self.lessonMarked.emit(id))
                lesson.fieldEdited.connect(lambda id, f, v: self.lessonFieldEdited.emit(id, f, v))
                lesson.deleteRequested.connect(lambda id: self.lessonDeleteRequest.emit(id))
                self.lesson_layout.addWidget(lesson)

        elif new_len < old_len:
            for i in range(new_len, old_len):
                widget = self.lesson_layout.itemAt(i).widget()
                if widget is not None:
                    widget.update_data(None)

    def _switch_to_edit_mode(self, checked: bool = False):
        self.edit_mode = bool(checked) and self._allow_edit
        Theme.implant(
            "edit-on" if self.edit_mode else "edit-off",
            self.control_panel,
        )
        for i in range(self.lesson_layout.count()):
            widget = self.lesson_layout.itemAt(i).widget()
            if widget is not None:
                widget.set_editable(self.edit_mode)
        self.add_lesson_button.setVisible(self.edit_mode)


    def _add_lesson(self, _):
        self.lessonAddRequest.emit()

    def set_editable(self, mode: bool):
        self._allow_edit = mode
        self.control_panel.setVisible(mode)
        if not mode:
            if self.control_panel.isChecked():
                self.control_panel.setChecked(False)  # сработает toggled
            elif self.edit_mode:
                self._switch_to_edit_mode(False)

    def set_marking_enabled(self, mode: bool):
        self.show_mark = mode
        for i in range(self.lesson_layout.count()):
            widget = self.lesson_layout.itemAt(i).widget()
            if widget is not None:
                widget.set_marking_enabled(mode)
