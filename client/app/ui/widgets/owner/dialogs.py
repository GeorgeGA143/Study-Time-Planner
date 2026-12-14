from datetime import date
from zoneinfo import ZoneInfo

from app.core.constants import NO_GROUP
from app.database.dataclasses import ServerRoles, User
from app.database.repositories import new_uuid
from app.managers.theme_manager import Theme
from app.ui.widgets.minor import Button, HBox, Input, Label, VBox
from app.utility.other import random_string
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import QComboBox, QDateEdit, QDialog, QWidget

from .GroupPicker import GroupPicker

_DIALOG_MARGINS_ = (50, 30, 50, 30)


class AddUserDialog(QDialog):
    def __init__(self, schedules, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новый пользователь")
        self.setObjectName("owner")

        self.name = Input("", "Введите имя пользователя(от 3 до 32 символов)", name="name")
        self.password = Input(random_string(), "Введите пароль(от 8 до 128 символов):", name="password")
        self.role = QComboBox()
        self.role.addItems([ServerRoles.USER, ServerRoles.ADMIN])
        self.role.setObjectName("role")
        self.group = GroupPicker(schedules, None, None)
        self._sel = (None, None)
        self.message = Label("", "msg")
        self.name.setMaxLength(32)
        self.password.setMaxLength(128)

        VBox(
            VBox(Label("Имя:"), self.name, stretches=[0, 0]),
            VBox(Label("Пароль:"), self.password, stretches=[0, 0]),
            VBox(Label("Роль:"), self.role, stretches=[0, 0]),
            VBox(Label("Группа:"), self.group, stretches=[0, 0]),
            self.message,
            HBox(
                Button("Отмена", lambda _: self.reject(), "cancel"),
                Button("Подтвердить", lambda _: self.accept(), "accept")
            ),
            parent=self,
            stretches=[0, (1, 0), (1, 0), (1, 0), (1, 0), (2, 0)]
        ).padding(30, 30, 30, 30)

        self.setFixedSize(550, 400)
        self.group.changed.connect(self._on_group)

    def _on_group(self, sid: str | None, gid: str | None):
        self._sel = (sid, gid)

    def accept(self) -> None:
        self.value = self.name.text().strip()
        if len(self.value) < 3:
            self.message.warning("Минимальная длина имени 3 символа!")
            return
        self.value = self.password.text().strip()
        if len(self.value) < 8:
            self.message.warning("Минимальная длина пароля 8 символов!")
            return
        return super().accept()

    def values(self) -> User:
        return User(
            new_uuid(),
            self.name.text().strip(),
            self.password.text().strip(),
            self.role.currentText(),
            self._sel[0],
            self._sel[1],
            True
        )


class ScheduleDialog(QDialog):
    def __init__(self, schedule: dict | None = None, parent=None):
        super().__init__(parent)
        schedule = schedule or {}
        self.setWindowTitle(
            "Новое расписание" if not schedule else "Изменить расписание"
        )
        self.setObjectName("owner")

        self.name = Input(
            str(schedule.get("name", "")), "Название расписания",
            name="name"
        )
        self.timezone = Input(
            str(schedule.get("timezone", "Europe/Moscow")),
            "Например, Asia/Bishkek", name="timezone"
        )
        self.semester_start = QDateEdit()
        self.semester_start.setCalendarPopup(True)
        self.semester_start.setDisplayFormat("yyyy-MM-dd")
        initial_date = self._as_date(schedule.get("semester_start"))
        self.semester_start.setDate(QDate(
            initial_date.year, initial_date.month, initial_date.day
        ))
        self.message = Label("", "msg")

        VBox(
            VBox(Label("Название:"), self.name, stretches=[0, 0]),
            VBox(Label("Часовой пояс (IANA):"), self.timezone, stretches=[0, 0]),
            VBox(Label("Дата начала семестра:"), self.semester_start, stretches=[0, 0]),
            self.message,
            HBox(
                Button("Отмена", lambda _: self.reject(), "cancel"),
                Button("Подтвердить", lambda _: self.accept(), "accept"),
            ),
            parent=self,
            stretches=[0, (1, 0), (1, 0), (1, 0), (2, 0)]
        ).padding(30, 30, 30, 30)

        self.setFixedSize(550, 400)

    @staticmethod
    def _as_date(value) -> date:
        if isinstance(value, date):
            return value
        if value:
            try:
                return date.fromisoformat(str(value))
            except ValueError:
                pass
        return date.today().replace(month=9, day=1)

    def accept(self) -> None:
        name = self.name.text().strip()
        timezone = self.timezone.text().strip()
        if not name:
            self.message.warning("Введите название расписания!")
            return
        try:
            ZoneInfo(timezone)
        except (KeyError, ValueError, OSError):
            self.message.warning("Введите существующий IANA-часовой пояс!")
            return
        super().accept()

    def values(self) -> dict[str, str]:
        selected = self.semester_start.date()
        return {
            "name": self.name.text().strip(),
            "timezone": self.timezone.text().strip(),
            "semester_start": selected.toString("yyyy-MM-dd"),
        }


class PasswordDialog(QDialog):
    def __init__(self, parent = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Смена пароля")
        self.value = random_string()
        self.password = Input(self.value, "Пароль..")
        self.password.setMaxLength(128)
        self.message = Label("", "msg")

        VBox(
            VBox(
                Label("Введите новый пароль(от 8 до 128 символов):", "header"),
                self.password, self.message,
                stretches=[(1, 10), (1, 10), (1, 10), 1]
            ),
            HBox(
                Button("Отмена", lambda _: self.reject(), "cancel"),
                Button("Подтвердить", lambda _: self.accept(), "accept"),
                stretches=[2, (2, 2)]
            ),
            parent=self,
            stretches=[(1, 4), 4, 1]
        )
        self.setFixedSize(400, 200)

    def accept(self) -> None:
        self.value = self.password.text().strip()
        if len(self.value) < 8:
            self.message.warning("Минимальная длина пароля 8 символов!")
            return

        return super().accept()


class ConfirmDelete(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("owner")
        self.setWindowTitle("Подтверждение")

        VBox(
            Label("Вы действительно хотите удалить выбранное расписание?",
                  "group-delete"),
            Button("Нет", lambda _: self.reject(), "cancel"),
            Button("Да", lambda _: self.accept(), "accept"),
            parent=self,
            stretches=[0, (1, 0)],
        ).align(Qt.AlignmentFlag.AlignCenter).padding(*_DIALOG_MARGINS_)


class RenameRequests(QDialog):
    def __init__(self, target: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Заявки")

        self.data = {}
        self.done_btn = Button("Готово", self.accept, "close")
        load = []
        if not hasattr(parent, target):
            return
        
        obj = getattr(parent, target)

        if not obj or not isinstance(obj, dict):
            VBox(
                VBox(Label("Нет заявок", "no-requests"))
                .align(Qt.AlignmentFlag.AlignCenter),
                self.done_btn,
                stretches=[1],
                parent=self
            ).padding(40, 20, 40, 20)
            return

        self.data[target] = {}

        for id, u in obj.items():
            def _on_ok(c, id=id):
                Theme.implant("pending" if c else "accept", ok)
                self.data[target][id] = c

            ok = Button("", _on_ok, "rename-accept")
            ok.setCheckable(True)
            Theme.implant("accept", ok)

            load.append(HBox(
                Label(f"{parent._users[id].username} хочет сменить имя на {u["username"]}", "content"),
                ok,
                stretches=[1],
            ))

        VBox(
            VBox(*load)
            .align(Qt.AlignmentFlag.AlignTop)
            .padding(*_DIALOG_MARGINS_),
            self.done_btn,
            stretches=[1],
            parent=self
        ).padding(4, 4, 4, 16)

    def get(self, target: str):
        p = self.parent()
        return self.data.get(target, {})