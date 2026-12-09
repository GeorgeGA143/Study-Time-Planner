from app.database.dataclasses import User
from app.managers.theme_manager import Theme
from app.ui.widgets.minor import Button, HBox, Label, VBox
from app.ui.widgets.owner.dialogs import AddUserDialog, RenameRequests
from app.ui.widgets.owner.UserCard import UserCard
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QScrollArea, QWidget


class UsersControl(QWidget):
    userAdded = pyqtSignal(object)
    userChanged = pyqtSignal(str, str, object)
    userDeleted = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._schedules = {}
        self._users: dict[str, User] = {}
        self._rename_requests = []
        self.add_btn = Button("Добавить", self.add_requested, name="big-add")
        Theme.implant("add", self.add_btn)
        self.add_btn.setIconSize(QSize(20, 20))
        self.list_box = QWidget()
        self.list_layout = VBox(parent=self.list_box, stretches=[1])

        self.scrolla = QScrollArea()
        self.scrolla.setWidgetResizable(True)
        self.scrolla.setWidget(self.list_box)

        # Плавающая кнопка: родитель - scrolla, в layout не входит
        self.rename_btn = Button("Запросы", self._on_rename_clicked, name="rename-requests")
        self.rename_btn.setParent(self.scrolla)
        self.rename_btn.adjustSize()
        self.rename_btn.raise_()
        self._place_rename_btn()
    
        VBox(
            HBox(
                Label("Пользователи", "header").align(Qt.AlignmentFlag.AlignCenter),
                stretches=[1, 0]
            ),
            self.scrolla,
            self.add_btn,
            parent=self, stretches=[0, 1]
        ).padding(0, 0, 0, 0).setSpacing(0)

    def set_data(self, data):
        self._schedules = data[0]
        self._users = data[1]

        while self.list_layout.count() > 1:
            w = self.list_layout.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, user in enumerate(self._users.values()):
            card = UserCard(user, self._schedules)
            card.changedRequest.connect(self._on_user_change)
            card.deleteRequest.connect(self._on_user_delete)
            self.list_layout.insertWidget(i, card)

    def add_requested(self):
        dialog = AddUserDialog(self._schedules, self)
        if dialog.exec() == AddUserDialog.DialogCode.Accepted:
            user = dialog.values()
            self._users[user.id] = user
            self.userAdded.emit(user)
            self.set_data((self._schedules, self._users))

    def _on_user_change(self, user_id: str, property: str, value: object):
        user = self._users.get(user_id)
        if user and getattr(user, property) != value:
            setattr(user, property, value)
            self.userChanged.emit(user_id, property, value)

    def _on_user_delete(self, user_id: str):
        if user_id not in self._users:
            return
        del self._users[user_id]
        self.userDeleted.emit(user_id)
        self.set_data((self._schedules, self._users))

    def _place_rename_btn(self):
        margin = 8
        btn = self.rename_btn
        # учитываем ширину вертикального скроллбара, чтобы не перекрывать его
        sb = self.scrolla.verticalScrollBar()
        sb_w = sb.width() if sb.isVisible() else 0
        x = self.scrolla.width() - btn.width() - sb_w - margin
        btn.move(max(x, 0), margin)
        btn.raise_()

    def resizeEvent(self, a0):
        super().resizeEvent(a0)
        self._place_rename_btn()

    def showEvent(self, a0):
        super().showEvent(a0)
        self._place_rename_btn()

    def _on_rename_clicked(self):
        dialog = RenameRequests(self)
        if dialog.exec() == RenameRequests.DialogCode.Accepted:
            for id in dialog.get():
                # TODO: Реализовать отправку
                pass