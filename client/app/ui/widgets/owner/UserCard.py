from app.database.dataclasses import ServerRoles, User
from app.ui.widgets.minor import Button, CheckBox, HBox, Input
from app.ui.widgets.owner.dialogs import PasswordDialog
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QFrame, QSizePolicy, QStyledItemDelegate

from .GroupPicker import GroupPicker

ROLES = ServerRoles.USER, ServerRoles.ADMIN


class UserCard(QFrame):
    changedRequest = pyqtSignal(str, str, object)
    deleteRequest = pyqtSignal(str)

    def __init__(self, user: User, schedules):
        super().__init__()
        self.user_id = user.id
        self._is_owner = str(user.role) == ServerRoles.OWNER
        self._ready = False
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.name = Input(
            user.username,
            "Имя пользователя",
            lambda text: self.changedRequest.emit(self.user_id, "username", text),
            handler_on_focus_out=True
        )
        self.role = QComboBox()
        self.role.setObjectName("role")
        self.role.setItemDelegate(QStyledItemDelegate())
        self.change_password = Button(
            "Сменить пароль",
            self.password_change,
            "password"
        )
        self.group = GroupPicker(
            schedules,
            user.schedule_id,
            user.group_id,
        )
        self.active = CheckBox("Активен", on_check=self._apply_active)
        self._fields = (self.name, self.role, self.group)

        self.name.setFixedWidth(250)

        self.role.addItems(ROLES)
        self.role.setFixedWidth(80)
        if self._is_owner:
            self.role.addItem(ServerRoles.OWNER)
        self.role.setCurrentText(user.role)
        self.role.currentTextChanged.connect(
            lambda role: self.changedRequest.emit(self.user_id, "role", role)
        )
        self.group.changed.connect(
            lambda sid, gid: (
                self.changedRequest.emit(self.user_id, "schedule_id", sid),
                self.changedRequest.emit(self.user_id, "group_id", gid),
            )
        )
        self.group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.active.setChecked(user.is_active)

        HBox(
            self.name, self.role, self.group, self.active,
            self.change_password, Button("Удалить", self._delete, "user-delete"),
            parent=self, stretches=[0, 0, 1]
        )
        self._apply_active(user.is_active)
        self._ready = True
        if self._is_owner:
            self.setEnabled(False)

    def password_change(self, _):
        dialog = PasswordDialog(self)
        if dialog.exec() == PasswordDialog.DialogCode.Accepted:
            self.changedRequest.emit(self.user_id, "password", dialog.value)

    def _apply_active(self, value: bool | Qt.CheckState):
        active = (
            value == Qt.CheckState.Checked
            if isinstance(value, Qt.CheckState)
            else bool(value)
        )
        for w in self._fields:
            w.setEnabled(active)
        self.change_password.setEnabled(active)
        if self._ready:
            self.changedRequest.emit(self.user_id, "is_active", active)

    def _delete(self, _):
        self.deleteRequest.emit(self.user_id)
