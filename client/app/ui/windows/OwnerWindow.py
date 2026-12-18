from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.constants import AUTH_LEVEL, HTTP, MAIN_ROUTES
from app.core.settings import settings
from app.database.dataclasses import ServerRoles, User
from app.database.repositories import new_uuid
from app.managers.auth_manager import auth_manager
from app.managers.theme_manager import Theme
from app.network.workers import NetworkWorker, worker_manager
from app.ui.widgets.minor import Button, Frame, HBox, Label, VBox
from app.ui.widgets.owner.SchedulePanel import SchedulePanel
from app.ui.widgets.owner.UserControl import UsersControl
from app.ui.widgets.SettingsMenu import SettingsMenu
from app.utility.awaiter import LoadingOverlay
from app.utility.other import parse_error
from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QWidget,
)


class OwnerWindow(QMainWindow):
    refreshRequested = pyqtSignal()

    def __init__(self, username: str):
        super().__init__()
        self.owner = True
        self.setObjectName("main")
        Theme.set_thematic("main", self)

        self.schedules: dict[str, dict[str, Any]] = {}
        self.users: dict[str, User] = {}
        self.schedule_selected: str | None = None
        self._user_changes: dict[str, dict[str, Any]] = {}
        self._new_users: set[str] = set()
        self._deleted_users: set[str] = set()
        self._schedule_operations: list[Callable[[], None]] = []
        self._schedule_deletions: list[str] = []
        self._saving = False
        self._allow_close = False
        self._close_after_save = False
        self._logout_after_save = False
        self.loading = LoadingOverlay(self)

        self.refresh_button = Button("", self._on_refresh_clicked, "refresh")
        self.refresh_button.setIconSize(QSize(32, 32))
        Theme.implant("refresh", self.refresh_button)
        self.refresh_button.setToolTip("Обновить с сервера")

        self.save_button = Button("", self._save_request, "save")
        self.save_button.setIconSize(QSize(32, 32))
        Theme.implant("save", self.save_button)
        self.save_button.setToolTip("Сохранить изменения")

        self.theme_style = Button("", name="theme")
        self.theme_style.setCheckable(True)
        self.theme_style.toggled.connect(self._switch_theme_mode)
        self.theme_style.setIconSize(QSize(32, 32))
        if settings.dark_bit:
            self.theme_style.setChecked(settings.dark_bit)
        else:
            self._switch_theme_mode(False)

        settings_btn = Button("", self._show_settings, "settings")
        settings_btn.setIconSize(QSize(32, 32))
        Theme.implant("settings", settings_btn)
        settings_btn.setToolTip("Настройки")

        self.greeting = Label(f"Добро пожаловать {username}!", "greeting")
        topper = Frame(HBox(
            self.greeting,
            self.refresh_button,
            self.save_button, self.theme_style, settings_btn,
            stretches=[0, (1, 0), 0, 0, 0],
        ), name="topper")

        self.users_panel = UsersControl()
        self.schedule_control = SchedulePanel()
        self.schedule_list = QListWidget()
        self._rename_request_timer = QTimer(self)
    
        self._rename_request_timer.setInterval(30_000)

        left_w = QWidget()
        left_w.setObjectName("owner-left")
        VBox(
            Label("Расписания", "header").align(Qt.AlignmentFlag.AlignCenter),
            self.schedule_list,
            self.schedule_control,
            parent=left_w,
            stretches=[0, 0, 0]
        ).padding(0, 0, 0, 0).setSpacing(0)

        body = HBox(left_w, self.users_panel, stretches=[1, 2])

        central = QWidget()
        VBox(
            topper,
            body,
            parent=central,
        ).padding(30, 20, 30, 30).setSpacing(20)
        self._wire_signals()
        self.setCentralWidget(central)
        self.setWindowTitle(settings.APP)
        self.resize(1300, 950)

    def resizeEvent(self, a0) -> None:
        super().resizeEvent(a0)
        self.loading.resize(self.size())

    def _wire_signals(self) -> None:
        self._rename_request_timer.timeout.connect(self._on_rename_update)
        self.schedule_control.scheduleAddRequest.connect(self._on_schedule_add)
        self.schedule_control.scheduleRenameRequest.connect(self._on_schedule_change)
        self.schedule_control.scheduleDeleteRequest.connect(self._on_schedule_delete)
        self.schedule_list.itemClicked.connect(self._on_schedule_selected)
        self.users_panel.userAdded.connect(self._on_user_added)
        self.users_panel.userChanged.connect(self._on_user_changed)
        self.users_panel.userDeleted.connect(self._on_user_deleted)
        self.users_panel.renameAccepted.connect(self._on_rename_accept)

    # --- loading and local staging ---
    def reload_data(self, data: list[Any]) -> None:
        if len(data) != 2 or not isinstance(data[0], dict) or not isinstance(data[1], dict):
            self._error("Сервер вернул некорректные данные владельца.")
            return
        self.schedules = {str(key): dict(value) for key, value in data[0].items()}
        self.users = dict(data[1])
        self._user_changes.clear()
        self._new_users.clear()
        self._deleted_users.clear()
        self.schedule_selected = None
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))
        self._on_rename_update()
        self._rename_request_timer.start()

    def _render_schedules(self) -> None:
        selected = self.schedule_selected
        self.schedule_list.clear()
        for schedule_id, schedule in sorted(
            self.schedules.items(), key=lambda item: item[1].get("name", "").lower()
        ):
            if schedule.get("_state") == "delete":
                continue
            item = QListWidgetItem(str(schedule.get("name", "Без имени")))
            item.setData(Qt.ItemDataRole.UserRole, schedule_id)
            self.schedule_list.addItem(item)
            if schedule_id == selected:
                self.schedule_list.setCurrentItem(item)
                self._on_schedule_selected(item)
        if not self.schedule_list.count():
            self.schedule_control.select(None, None)
        elif self.schedule_list.currentItem() is None:
            self.schedule_list.setCurrentRow(0)
            self._on_schedule_selected(self.schedule_list.currentItem())

    def _on_schedule_selected(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        schedule_id = str(item.data(Qt.ItemDataRole.UserRole))
        schedule = self.schedules.get(schedule_id)
        if schedule is None:
            return
        self.schedule_selected = schedule_id
        self.schedule_control.select(schedule_id, schedule)

    def _on_schedule_add(self, values: dict[str, str]) -> None:
        schedule_id = f"new-schedule:{new_uuid()}"
        self.schedules[schedule_id] = {
            "schedule_id": schedule_id,
            **values,
            "groups": [],
            "_state": "create",
        }
        self.schedule_selected = schedule_id
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))

    def _on_schedule_change(self, values: dict[str, str]) -> None:
        schedule = self.schedules.get(self.schedule_selected or "")
        if schedule is None or schedule.get("_state") == "delete":
            return
        for key in ("name", "timezone", "semester_start"):
            schedule[key] = values[key]
        if schedule.get("_state") != "create":
            schedule["_state"] = "update"
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))

    def _on_schedule_delete(self) -> None:
        schedule_id = self.schedule_selected
        schedule = self.schedules.get(schedule_id or "")
        if schedule is None:
            return
        if schedule.get("_state") == "create":
            del self.schedules[schedule_id]
        else:
            schedule["_state"] = "delete"
        for user in self.users.values():
            if user.schedule_id == schedule_id:
                user.schedule_id = None
                user.group_id = None
                if user.id not in self._new_users:
                    self._user_changes.setdefault(user.id, {}).update({
                        "schedule_id": None,
                        "group_id": None,
                    })
        self.schedule_selected = None
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))

    def _on_user_added(self, user: User) -> None:
        self._new_users.add(user.id)

    def _on_user_changed(self, user_id: str, field: str, value: Any) -> None:
        if user_id not in self._new_users:
            self._user_changes.setdefault(user_id, {})[field] = value

    def _on_user_deleted(self, user_id: str) -> None:
        if user_id in self._new_users:
            self._new_users.remove(user_id)
        else:
            self._deleted_users.add(user_id)
        self._user_changes.pop(user_id, None)

    # --- saving ---
    def _auth_headers(self, *, json_body: bool = False) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {settings.access_token}"}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _save_request(self, _checked: bool = False) -> bool:
        if self._saving:
            return False
        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()
        if not self._has_pending_changes():
            QMessageBox.information(self, "Сохранение", "Нет изменений для сохранения.")
            return True
        if not settings.access_token:
            QMessageBox.warning(
                self, "Ошибка сохранения", "Нет токена авторизации для сохранения изменений."
            )
            return False

        self._saving = True
        self.set_busy(True)
        self._schedule_operations = self._build_schedule_operations()
        self._schedule_deletions = [
            schedule_id for schedule_id, schedule in self.schedules.items()
            if schedule.get("_state") == "delete"
        ]
        self._run_next_schedule_operation()
        return True

    def _build_schedule_operations(self) -> list[Callable[[], None]]:
        operations: list[Callable[[], None]] = []
        for schedule_id, schedule in list(self.schedules.items()):
            state = schedule.get("_state")
            if state == "create":
                operations.append(lambda sid=schedule_id: self._create_schedule(sid))
            elif state == "update":
                operations.append(lambda sid=schedule_id: self._update_schedule(sid))
        return operations

    def _run_next_schedule_operation(self) -> None:
        if self._schedule_operations:
            self._schedule_operations.pop(0)()
            return
        self._run_next_user_operation()

    def _schedule_params(self, schedule: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": schedule["name"],
            "tz": schedule["timezone"],
            "semester_start": schedule["semester_start"],
        }

    def _create_schedule(self, temporary_id: str) -> None:
        schedule = self.schedules[temporary_id]
        worker = NetworkWorker(
            MAIN_ROUTES[1], HTTP.POST, self._schedule_params(schedule),
            headers=self._auth_headers(), params=True,
        )
        worker_manager.run(
            worker,
            lambda response: self._schedule_created(temporary_id, response),
            self._save_failed,
        )

    def _schedule_created(self, temporary_id: str, response: Any) -> None:
        if not isinstance(response, dict) or not response.get("schedule_id"):
            self._save_failed({"message": "Сервер не вернул id нового расписания."})
            return
        schedule = self.schedules.pop(temporary_id)
        schedule_id = str(response["schedule_id"])
        schedule.update(response)
        schedule["schedule_id"] = schedule_id
        schedule["groups"] = list(response.get("group_ids", {}).items())
        schedule.pop("_state", None)
        self.schedules[schedule_id] = schedule
        for user in self.users.values():
            if user.schedule_id == temporary_id:
                user.schedule_id = schedule_id
                if user.id not in self._new_users:
                    self._user_changes.setdefault(user.id, {})["schedule_id"] = schedule_id
        self.schedule_selected = schedule_id
        self._run_next_schedule_operation()

    def _update_schedule(self, schedule_id: str) -> None:
        schedule = self.schedules[schedule_id]
        worker = NetworkWorker(
            f"{MAIN_ROUTES[1]}/{schedule_id}", HTTP.PATCH,
            self._schedule_params(schedule), headers=self._auth_headers(), params=True,
        )
        worker_manager.run(
            worker,
            lambda response: self._schedule_updated(schedule_id, response),
            self._save_failed,
        )

    def _schedule_updated(self, schedule_id: str, response: Any) -> None:
        if not isinstance(response, dict):
            self._save_failed({"message": "Сервер вернул некорректное расписание."})
            return
        schedule = self.schedules[schedule_id]
        schedule.update(response)
        schedule["groups"] = list(response.get("group_ids", {}).items())
        schedule.pop("_state", None)
        self._run_next_schedule_operation()

    def _delete_schedule(self, schedule_id: str) -> None:
        worker = NetworkWorker(
            f"{MAIN_ROUTES[1]}/{schedule_id}", HTTP.DELETE,
            headers=self._auth_headers(),
        )
        worker_manager.run(
            worker,
            lambda _: self._schedule_deleted(schedule_id),
            self._save_failed,
        )

    def _schedule_deleted(self, schedule_id: str) -> None:
        self.schedules.pop(schedule_id, None)
        self._run_next_schedule_deletion()

    def _run_next_user_operation(self) -> None:
        if self._deleted_users:
            self._delete_user(next(iter(self._deleted_users)))
            return
        if self._new_users:
            self._create_user(next(iter(self._new_users)))
            return
        pending = next((user_id for user_id, changes in self._user_changes.items() if changes), None)
        if pending is not None:
            self._update_user(pending)
            return
        self._run_next_schedule_deletion()

    def _run_next_schedule_deletion(self) -> None:
        if self._schedule_deletions:
            self._delete_schedule(self._schedule_deletions.pop(0))
            return
        self._finish_save()

    def _on_rename_update(self):
        worker = NetworkWorker(
            f"{MAIN_ROUTES[0]}/rename/all", HTTP.GET, headers=self._auth_headers()
        )
        worker_manager.run(worker, self.users_panel.set_rename_request, self._auth_error)

    def _auth_error(self, error) -> bool:
        if isinstance(error, dict) and error.get("status_code") == 401:
            auth_manager.expire(parse_error(error)[0])
            return True
        return False

    def _on_rename_accept(self, user_id: str):
        worker = NetworkWorker(
            f"{MAIN_ROUTES[0]}/rename/{user_id}", HTTP.POST, headers=self._auth_headers()
        )
        worker_manager.run(worker, self._rename_accepted, self._rename_failed)

    def _rename_accepted(self, response):
        if not isinstance(response, dict) or not response.get("id") or not response.get("username"):
            self._error("Сервер вернул некорректный ответ на заявку.")
            return
        # Полная перезагрузка затёрла бы ещё не сохранённые правки владельца.
        user_id = response["id"]
        self.users_panel.remove_rename_request(user_id)
        if user_id in self.users and "username" not in self._user_changes.get(user_id, {}):
            self.users[user_id].username = response["username"]
            self.users_panel.set_data((self.schedules, self.users))

    def _rename_failed(self, error):
        if not self._auth_error(error):
            self._error(f"Не удалось принять заявку: {parse_error(error)[0]}")

    @staticmethod
    def _user_payload(user: User, *, include_password: bool) -> dict[str, Any]:
        payload = {
            "username": user.username.strip(),
            "role": str(user.role),
            "schedule_id": user.schedule_id,
            "group_id": user.group_id,
            "is_active": bool(user.is_active),
        }
        if include_password:
            payload["password"] = user.password
        return payload

    def _create_user(self, user_id: str) -> None:
        user = self.users[user_id]
        if len(user.password) < 8:
            self._save_failed({"message": f"Для пользователя {user.username!r} нужен пароль не короче 8 символов."})
            return
        worker = NetworkWorker(
            MAIN_ROUTES[0], HTTP.POST, self._user_payload(user, include_password=True),
            headers=self._auth_headers(json_body=True),
        )
        worker_manager.run(
            worker,
            lambda response: self._user_created(user_id, response),
            self._save_failed,
        )

    def _user_created(self, temporary_id: str, response: Any) -> None:
        if not isinstance(response, dict) or not response.get("id"):
            self._save_failed({"message": "Сервер не вернул id нового пользователя."})
            return
        user = self.users.pop(temporary_id)
        user.id = str(response["id"])
        user.password = ""
        self.users[user.id] = user
        self._new_users.remove(temporary_id)
        self._run_next_user_operation()

    def _update_user(self, user_id: str) -> None:
        changes = self._user_changes[user_id]
        worker = NetworkWorker(
            f"{MAIN_ROUTES[0]}/{user_id}", HTTP.PATCH, changes,
            headers=self._auth_headers(json_body=True),
        )
        worker_manager.run(
            worker,
            lambda response: self._user_updated(user_id, response),
            self._save_failed,
        )

    def _user_updated(self, user_id: str, response: Any) -> None:
        if not isinstance(response, dict):
            self._save_failed({"message": "Сервер вернул некорректные данные пользователя."})
            return
        user = self.users[user_id]
        for key in ("username", "role", "schedule_id", "group_id", "is_active"):
            if key in response:
                setattr(user, key, response[key])
        user.password = ""
        self._user_changes.pop(user_id, None)
        self._run_next_user_operation()

    def _delete_user(self, user_id: str) -> None:
        worker = NetworkWorker(
            f"{MAIN_ROUTES[0]}/{user_id}", HTTP.DELETE,
            headers=self._auth_headers(),
        )
        worker_manager.run(
            worker,
            lambda _: self._user_deleted(user_id),
            self._save_failed,
        )

    def _user_deleted(self, user_id: str) -> None:
        self._deleted_users.remove(user_id)
        self._run_next_user_operation()

    def _finish_save(self) -> None:
        self._saving = False
        self.set_busy(False)
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))
        if self._logout_after_save:
            self._logout_after_save = False
            auth_manager.logout()
            return
        if self._close_after_save:
            self._close_after_save = False
            self._allow_close = True
            self.close()
            return
        QMessageBox.information(self, "Сохранение", "Изменения сохранены на сервере.")

    def _save_failed(self, error: Any) -> None:
        self._saving = False
        self._close_after_save = False
        self._logout_after_save = False
        self._schedule_operations.clear()
        self._schedule_deletions.clear()
        if self._auth_error(error):
            return
        self.set_busy(False)
        self._render_schedules()
        self.users_panel.set_data((self.schedules, self.users))
        message, _ = parse_error(error)
        QMessageBox.warning(
            self, "Ошибка сохранения", f"Не удалось сохранить изменения: {message}"
        )

    def _on_refresh_clicked(self, _checked: bool = False) -> None:
        if self._saving:
            return
        if self._has_pending_changes():
            answer = QMessageBox.question(
                self, "Несохранённые изменения",
                "При обновлении несохранённые изменения будут потеряны. Продолжить?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.refreshRequested.emit()

    def _has_pending_changes(self) -> bool:
        return bool(
            self._new_users or self._deleted_users or self._user_changes
            or any(schedule.get("_state") for schedule in self.schedules.values())
        )

    # --- window state and settings ---
    def set_busy(self, busy: bool) -> None:
        self.save_button.setEnabled(not busy)
        self.refresh_button.setEnabled(not busy)
        if busy:
            self.loading.start_loading()
        else:
            self.loading.stop_loading()

    def _switch_theme_mode(self, is_dark: bool) -> None:
        settings.dark_bit = is_dark
        Theme.implant("dark-theme" if is_dark else "light-theme", self.theme_style)
        self.theme_style.setToolTip(f"{'Тёмный' if is_dark else 'Светлый'} режим")
        Theme.update()

    def _error(self, message: str) -> None:
        QMessageBox.warning(self, "Ошибка", message)

    def _show_settings(self, _checked: bool) -> None:
        dialog = SettingsMenu(AUTH_LEVEL.OWNER)
        dialog.usernameChanged.connect(self._on_owner_username_changed)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            settings_data = dialog.collect()
            theme_data = settings_data["theme"]
            if theme_data["theme_path"]:
                Theme.add(theme_data["theme_path"])
            settings.theme = theme_data["selected"]
            Theme.update()
            Theme.delete(theme_data["delete_list"])
        elif dialog.logout_requested:
            self._request_logout()

    def _request_logout(self) -> None:
        if self._saving:
            return
        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()
        if self._has_pending_changes():
            answer = QMessageBox.question(
                self,
                "Несохранённые изменения",
                "Сохранить изменения перед выходом?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Yes:
                self._logout_after_save = True
                if not self._save_request():
                    self._logout_after_save = False
                return
            self._user_changes.clear()
            self._new_users.clear()
            self._deleted_users.clear()
        auth_manager.logout()

    def _on_owner_username_changed(self, new_username: str) -> None:
        self.greeting.setText(f"Добро пожаловать {new_username}!")
        updated = False
        for user in self.users.values():
            if str(user.role) == ServerRoles.OWNER:
                user.username = new_username
                updated = True
                break
        if updated:
            self.users_panel.set_data((self.schedules, self.users))

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        def _exit():
            self._rename_request_timer.stop()
            a0.accept()
    
        if a0 is None:
            return
        if self._allow_close:
            self._allow_close = False
            _exit()
            return
        if self._saving:
            a0.ignore()
            return
        if not self._has_pending_changes():
            _exit()
            return
        answer = QMessageBox.question(
            self, "Несохранённые изменения", "Сохранить изменения перед выходом?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._close_after_save = True
            if not self._save_request():
                self._close_after_save = False
            a0.ignore()
        elif answer == QMessageBox.StandardButton.No:
            _exit()
        else:
            a0.ignore()
