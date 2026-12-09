from app.core.app_state import AppState
from app.database.service import schedule_service
from app.managers.theme_manager import Theme
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QFrame, QWidget

from .minor import Button, HBox, Input, Label, VBox

_DIALOG_MARGINS_ = (50, 30, 50, 30)


class GroupPanel(QFrame):
    groupAddRequest = pyqtSignal(str)
    groupRenameRequest = pyqtSignal(str)
    groupDeleteRequest = pyqtSignal()

    def __init__(self, state: AppState) -> None:
        super().__init__()

        self.app_state = state
        self.add_button = Button("", self.on_add_click, "add")
        self.rename_button = Button("", self.on_rename_click, "rename")
        self.delete_button = Button("", self.on_delete_click, "delete")

        self.add_button.setToolTip("Добавить группу")
        self.rename_button.setToolTip("Изменить название")
        self.delete_button.setToolTip("Удалить группу")

        Theme.implant("add", self.add_button)
        Theme.implant("rename", self.rename_button)
        Theme.implant("delete", self.delete_button)

        self.add_button.setIconSize(QSize(20, 20))
        self.rename_button.setIconSize(QSize(20, 20))
        self.delete_button.setIconSize(QSize(20, 20))

        HBox(
            self.add_button,
            self.rename_button,
            self.delete_button,
            parent=self
        ).padding(0, 0, 0, 0)

    def on_add_click(self, _):
        if self.app_state.schedule_id is None:
            return
        dialog = Confirm(
            "Создание группы",
            "Для создания новой группы введите название:",
            parent=self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.groupAddRequest.emit(dialog.get_name())

    def on_rename_click(self, _):
        if self.app_state.group_id is None:
            return
        group = schedule_service.groups.get(self.app_state.group_id)
        if group is None:
            return

        dialog = Confirm(
            "Переименовать группу",
            "Введите новое название группы:",
            group.name, self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.groupRenameRequest.emit(dialog.get_name())

    def on_delete_click(self, _):
        if self.app_state.group_id is None:
            return
        if ConfirmDelete(self).exec() == QDialog.DialogCode.Accepted:
            self.groupDeleteRequest.emit()


class Confirm(QDialog):
    def __init__(
        self, title: str, label: str,
        init_text: str = "Без имени",
        parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.setObjectName("confirm")
        self.setWindowTitle(title)

        self.group_name = init_text.strip()
        self.ok_button = Button(
            "Подтвердить", lambda _: self.accept(), "accept")
        self.ok_button.setEnabled(bool(self.group_name))

        VBox(
            Label(label, "name-enter"),
            Input(init_text, "Название группы..", self.on_input),
            HBox(
                self.ok_button,
                Button("Отмена", lambda _: self.reject(), "decline"),
            ).align(Qt.AlignmentFlag.AlignRight),
            parent=self,
        ).align(Qt.AlignmentFlag.AlignCenter).setContentsMargins(
            *_DIALOG_MARGINS_)

    def on_input(self, name: str):
        self.group_name = name.strip()
        self.ok_button.setEnabled(bool(self.group_name))

    def get_name(self) -> str:
        return self.group_name


class ConfirmDelete(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("confirm-delete")
        self.setWindowTitle("Подтверждение")

        VBox(
            Label("Вы действительно хотите удалить выбранную группу?",
                  "group-delete"),
            Button("Нет", lambda _: self.reject(), "dialog-cancel"),
            Button("Да", lambda _: self.accept(), "dialog-accept"),
            parent=self,
            stretches=[0, (1, 0)],
        ).align(Qt.AlignmentFlag.AlignCenter).setContentsMargins(
            *_DIALOG_MARGINS_)