from urllib.parse import urlsplit

from app.core.constants import API_URL, HTTP, LOGIN_LABELS
from app.core.settings import settings
from app.managers.auth_manager import auth_manager
from app.managers.theme_manager import Theme
from app.network.workers import NetworkWorker, worker_manager
from app.ui.widgets.minor import Button, HBox, Input, Label, VBox
from app.utility import LoadingOverlay
from app.utility.widgets import disable_as_timer
from PyQt6 import QtGui
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QLineEdit, QMessageBox, QWidget


class LoginWindow(QWidget):
    loginRequested = pyqtSignal(str, str)
    guestRequested = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        
        Theme.set_thematic("login_window", self)

        self.setWindowTitle("Вход в аккаунт")
        self.login = ""
        self.password = ""
        self.cooldown = 0

        self.loading = LoadingOverlay(self)
        greeting = Label("Добро пожаловать!", "greeting").align(
            Qt.AlignmentFlag.AlignCenter
        )
        if not API_URL:
            Button("Подключиться", self.show_server_link_input, "server-link", parent=self)
        self.label = Label(LOGIN_LABELS[0], "enter")
        self.input1 = Input("", "Логин...", self._input1_control)
        self.input2 = Input("", "Пароль...", self._input2_control, "password")
        self.input2.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_button = Button("Войти", self.login_attempt, "login")
        self.nologin_button = Button(
            "Продолжить без аккаунта", self.no_login, "no-login"
        )

        self.input1.setProperty("right", "yes")
        self.input2.setProperty("right", "yes")
        self.label.warning(ok=True)

        inner_layout = VBox(self.input1, self.input2)
        inner_layout.setContentsMargins(10, 0, 10, 0)
        layout = VBox(
            greeting,
            self.label,
            inner_layout,
            self.login_button,
            self.nologin_button,
            stretches=[1, 1, 1, 1, 1, 1],
        )
        layout.setContentsMargins(30, 30, 30, 30)
        self.setLayout(layout)
        self.resize(500, 250)
        self.move(700, 325)

    def resizeEvent(self, a0) -> None:
        super().resizeEvent(a0)
        self.loading.resize(self.size())

    def _input1_control(self, value: str):
        self.login = value

    def _input2_control(self, value: str):
        self.password = value

    def set_busy(self, busy: bool):
        for widget in (self.input1, self.input2, self.login_button, self.nologin_button):
            widget.setEnabled(not busy)
        if busy:
            self.loading.start_loading()
        else:
            self.loading.stop_loading()

    def mark_warn_input(self, indexes: tuple[bool, ...] = (False, False)):
        for i, bit in enumerate(indexes):
            (
                self.input1, self.input2
            )[i % 2].setProperty("right", "yes" if bit else "no")

    def set_cooldown(self, seconds: int):
        disable_as_timer(self.login_button, seconds, self._cooldown_finished)
        self.cooldown = seconds

    def _cooldown_finished(self):
        self.label.setText(LOGIN_LABELS[0])
        settings.cooldown = 0
        self.cooldown = 0

    def show_error(self, message: str):
        self.label.warning(message)

    def reset_form(self):
        self.login = ""
        self.password = ""
        self.input1.blockSignals(True)
        self.input2.blockSignals(True)
        self.input1.clear()
        self.input2.clear()
        self.input1.blockSignals(False)
        self.input2.blockSignals(False)
        self.mark_warn_input((True, True))
        self.label.setText(LOGIN_LABELS[0])
        self.label.warning(ok=True)

    def login_attempt(self, _checked=False):
        username = self.login.strip()
        if not username or not self.password:
            self.label.setText(LOGIN_LABELS[1])
            self.mark_warn_input((bool(username), bool(self.password)))
            return
        self.mark_warn_input((True, True))
        self.loginRequested.emit(username, self.password)

    def no_login(self):
        self.guestRequested.emit(self.login.strip())

    def show_server_link_input(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Подключение")
        dialog.setObjectName("server-link-input")
        input = Input(settings.base_url, "https://...")
        VBox(
            Label("Введите ссылку на активный сервер"),
        input,
            HBox(
                Button("Отмена", lambda: dialog.reject(), "decline"),
                Button("Подтвердить", lambda: dialog.accept(), "accept")
            ),
            parent=dialog,
            stretches=[4, (1, 4), (2, 4), 2]
        ).padding(55, 40, 55, 40)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            params = (self, "Ошибка", "Ошибка соединения. Проверьте корректность ссылки")
            new_url = input.text().strip().rstrip('/')
            try:
                parsed = urlsplit(new_url)
                if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                        or parsed.username is not None or parsed.query or parsed.fragment
                        or parsed.port == 0):
                    raise ValueError
            except ValueError:
                QMessageBox.warning(*params)
                return

            def _on_link_ok(response):
                self.set_busy(False)
                if isinstance(response, dict) and response.get("status") == "ok":
                    auth_manager.change_server(new_url)
                else:
                    QMessageBox.warning(*params)

            worker = NetworkWorker(new_url + "/health", HTTP.GET)
            self.set_busy(True)
            worker_manager.run(
                worker, _on_link_ok,
                lambda _: ( self.set_busy(False), QMessageBox.warning(*params) )
            )
        else: self.set_busy(False)

    def closeEvent(self, a0: QtGui.QCloseEvent | None) -> None:
        if self.cooldown:
            settings.cooldown = self.cooldown
        return super().closeEvent(a0)
