from app.managers.theme_manager import Theme
from app.ui.widgets.minor import Button, HBox
from app.ui.widgets.owner.dialogs import ConfirmDelete, ScheduleDialog
from PyQt6.QtCore import QSize, pyqtSignal
from PyQt6.QtWidgets import QDialog, QFrame


class SchedulePanel(QFrame):
    scheduleAddRequest = pyqtSignal(object)
    scheduleRenameRequest = pyqtSignal(object)
    scheduleDeleteRequest = pyqtSignal()

    def __init__(self, ) -> None:
        super().__init__()
        self.target_schedule = None
        self.schedule = None

        self.add_button = Button("", self.on_add_click, "add")
        self.rename_button = Button("", self.on_rename_click, "rename")
        self.delete_button = Button("", self.on_delete_click, "delete")

        self.add_button.setToolTip("Добавить расписание")
        self.rename_button.setToolTip("Изменить название")
        self.delete_button.setToolTip("Удалить расписание")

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

    def select(self, id: str | None, schedule: dict | None):
        self.target_schedule = id
        self.schedule = schedule

    def on_add_click(self, _):
        dialog = ScheduleDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.scheduleAddRequest.emit(dialog.values())

    def on_rename_click(self, _):
        if self.target_schedule is None:
            return

        dialog = ScheduleDialog(self.schedule, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.scheduleRenameRequest.emit(dialog.values())

    def on_delete_click(self, _):
        if self.target_schedule is None:
            return
        if ConfirmDelete(self).exec() == QDialog.DialogCode.Accepted:
            self.scheduleDeleteRequest.emit()

