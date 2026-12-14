import time
from collections.abc import Iterable

from app.core.constants import APP_DIR, AUTH_LEVEL, RENAME_TIMEOUT
from app.core.settings import settings
from app.managers.auth_manager import auth_manager
from app.managers.theme_manager import Theme
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QMenu,
    QStyledItemDelegate,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from .minor import Button, CheckBox, HBox, Input, Label, VBox

RENAME_STATUS = (
    "Запрос на смену имени отправлен",
    "Вы уже отправляли запрос недавно",
    "Ошибка соединения, попробуйте позже",
)


class SettingsMenu(QDialog):
    usernameChanged = pyqtSignal(str)

    def __init__(self, role: AUTH_LEVEL) -> None:
        super().__init__()

        self.role = role
        self.logout_requested = False
        Theme.set_thematic("settings", self)
        auth_manager.rename_result.connect(self._on_rename_request_result)
        auth_manager.owner_rename_result.connect(self._on_owner_rename_result)
        self.finished.connect(self._disconnect_signals)

        self.setWindowTitle("Настройки")

        self.new_theme_path: str | None = None
        self.new_username = settings.username

        weekends = QGroupBox()
        weekends.setObjectName("weekends")
        self.sunday_check = CheckBox("Воскресенье", "sunday")
        self.saturday_check = CheckBox("Суббота", "saturday")

        hide_data = settings.weekend_hide
        self.sunday_check.setChecked(hide_data.get("sunday", False))
        self.saturday_check.setChecked(hide_data.get("saturday", False))

        themes = QGroupBox()
        themes.setObjectName("themes")
        self.theme_select = QComboBox()
        self.set_theme_path = Button(
            "Добавить кастомную тему", self._themes_path, "theme-add"
        )

        themes_list = Theme.list()
        self.theme_select.addItems(["No Theme"] + themes_list)
        self.theme_select.setCurrentText(settings.theme)
        self.theme_select.setObjectName("theme")
        self.theme_select.setItemDelegate(QStyledItemDelegate())
        self.clear_theme_cache_button = ThemePicker(themes_list)

        has_timeout = (
            role not in (AUTH_LEVEL.NONE, AUTH_LEVEL.OWNER)
            and float(settings.rename_request_timeout) > time.time()
        )
        status_text = RENAME_STATUS[1] if has_timeout else ""

        auth = QGroupBox()
        auth.setObjectName("auth")
        self.new_username_input = Input(
            self.new_username, "Введите новое имя",
            self._on_new_username_change, "username",
        )
        button_label = (
            "Сохранить" if role in (AUTH_LEVEL.NONE, AUTH_LEVEL.OWNER) else "Отправить"
        )
        self.send_new_username_button = Button(
            button_label,
            self._on_rename_submit,
            "username-send",
        )
        self.new_username_request_return = Label(
            status_text,
            "username-status",
        )
        self.send_new_username_button.setEnabled(not has_timeout)

        VBox(
            Label("Скрыть выходные", "weekends-header").align(Qt.AlignmentFlag.AlignCenter),
            HBox(
                self.sunday_check,
                self.saturday_check,
                stretches=[(1, 2), (2, 1), 2]
            ),
            parent=weekends,
        )
        VBox(
            Label("Темы", "themes-header").align(Qt.AlignmentFlag.AlignCenter),
            self.theme_select,
            HBox(
                self.clear_theme_cache_button,
                self.set_theme_path,
                stretches=[0, (1, 0)]
            ),
            parent=themes
        )
        VBox(
            Label("Управление аккаунтом", "auth-header").align(Qt.AlignmentFlag.AlignCenter),
            HBox(
                self.new_username_input,
                self.send_new_username_button,
            ),
            self.new_username_request_return,
            Button("Сменить аккаунт", self.logout_signal, "logout"),
            parent=auth,
            stretches=[0, 0, 0]
        )

        settings_w = QWidget()
        VBox(
            weekends,
            themes,
            auth,
            parent=settings_w,
        ).setSpacing(20)

        self.submit = Button("Готово", lambda _: self.accept(), "submit")
        VBox(
            settings_w,
            self.submit,
            parent=self,
        ).setContentsMargins(50, 30, 50, 30)

        weekends.setHidden(role == AUTH_LEVEL.OWNER)

        self.resize(600, 400)

    def _disconnect_signals(self, *_):
        for signal, slot in (
            (auth_manager.rename_result, self._on_rename_request_result),
            (auth_manager.owner_rename_result, self._on_owner_rename_result),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def _themes_path(self, _):
        path, _flt = QFileDialog.getOpenFileName(
            self, "Выберите файл с вашей темой",
            str(APP_DIR), "*.qsstheme",
        )
        if path:
            self.new_theme_path = path

    def _on_new_username_change(self, value: str):
        self.new_username = value.strip()

    def _on_rename_submit(self, _=False):
        new_username = self.new_username_input.text().strip()
        self.new_username = new_username
        if not new_username:
            self.new_username_request_return.setText("Введите новое имя пользователя")
            return
        if new_username == settings.username:
            self.new_username_request_return.setText("Новое имя совпадает с текущим")
            return

        if self.role == AUTH_LEVEL.NONE:
            settings.username = new_username
            self.new_username_request_return.setText("Имя пользователя изменено")
            self.usernameChanged.emit(new_username)
            return

        if self.role == AUTH_LEVEL.OWNER:
            if not (3 <= len(new_username) <= 32):
                self.new_username_request_return.setText(
                    "Имя должно быть от 3 до 32 символов"
                )
                return
            self.send_new_username_button.setEnabled(False)
            self.new_username_request_return.setText("Сохранение...")
            auth_manager.rename_owner(new_username)
            return

        auth_manager.request_rename(new_username)

    def logout_signal(self, _):
        dialog = QDialog(self)
        VBox(
            Label("Вы действительно хотите выйти из аккаунта?", "logout-ensure"),
            HBox(
                Button("Да", lambda _: dialog.accept(), "accept"),
                Button("Нет", lambda _: dialog.reject(), "cancel"),
                stretches=[3, (1, 3)],
            ),
            parent=dialog,
            stretches=[4, (1, 4)],
        ).setContentsMargins(45, 35, 45, 35)
        dialog.setWindowTitle("Подтверждение")
        dialog.setObjectName("logout")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.logout_requested = True
            self.reject()

    def _on_rename_request_result(self, code):
        if self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.OWNER):
            return
        self.new_username_request_return.setText(RENAME_STATUS[code])
        if code < 2:
            self.send_new_username_button.setEnabled(False)
        if code == 0:
            settings.rename_request_timeout = time.time() + RENAME_TIMEOUT

    def _on_owner_rename_result(self, success: bool, info: str):
        if self.role != AUTH_LEVEL.OWNER:
            return
        self.send_new_username_button.setEnabled(True)
        if success:
            self.new_username = info
            self.new_username_input.setText(info)
            self.new_username_request_return.setText("Имя пользователя изменено")
            self.usernameChanged.emit(info)
        else:
            self.new_username_request_return.setText(info)

    def collect(self):
        return {
            "weekend_hide": {
                "saturday": self.saturday_check.checkState() == Qt.CheckState.Checked,
                "sunday": self.sunday_check.checkState() == Qt.CheckState.Checked
            },
            "theme": {
                "selected": self.theme_select.currentText(),
                "theme_path": self.new_theme_path,
                "delete_list": self.clear_theme_cache_button.selected_themes()
            }
        }

    def showEvent(self, a0) -> None:
        self.submit.setFocus()
        return super().showEvent(a0)


class ThemePicker(QToolButton):
    def __init__(self, themes: Iterable[str], parent=None):
        super().__init__(parent)
        self.setObjectName("theme-picker")

        self._checkboxes: list[CheckBox] = []
        self._menu = QMenu(self)
        self._menu.setObjectName("theme-picker")
        self.setMenu(self._menu)
        self._menu.aboutToShow.connect(self._sync_menu_width)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        for theme in themes:
            action = QWidgetAction(self._menu)
            checkbox = CheckBox(theme)
            checkbox.setChecked(False)
            checkbox.toggled.connect(self._update_text)
            checkbox.setObjectName("theme-delete")

            action.setDefaultWidget(checkbox)
            self._menu.addAction(action)
            self._checkboxes.append(checkbox)

        self.setEnabled(bool(self._checkboxes))
        self._update_text()
    
    def _sync_menu_width(self) -> None:
        self._menu.setMinimumWidth(self.width())

    def selected_themes(self) -> list[str]:
        return [
            checkbox.text()
            for checkbox in self._checkboxes
            if checkbox.isChecked()
        ]

    def _update_text(self, _checked: bool = False) -> None:
        count = len(self.selected_themes())
        if not self._checkboxes:
            self.setText("Нет доступных тем")
        else:
            self.setText(f"Выбрано: {count}" if count else "Выбрать темы для удаления")