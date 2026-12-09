from urllib.parse import urlparse

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QDialog, QMessageBox

from app.core.constants import (
    ALWAYS_EDITABLE,
    APP_DIR,
    AUTH_LEVEL,
    HTTP,
)
from app.core.settings import settings
from app.database.service import schedule_service
from app.managers.auth_manager import auth_manager
from app.network.data_loader import DataLoader
from app.network.workers import NetworkWorker, worker_manager
from app.ui.widgets.EnterPath import EnterPath, Mode
from app.ui.windows import LoginWindow, MainWindow, OwnerWindow


class AppController(QObject):
    def __init__(self):
        super().__init__()
        self.login_window = None
        self.main_window = None
        self._active_role = None
        self._active_username = ""
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._load_active_data)
        self._offline = False
        self._reconnect_probing = False
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setInterval(10_000)
        self._reconnect_timer.timeout.connect(self._probe_reconnect)

        self.loader = DataLoader(self)
        # signals
        self.loader.loaded.connect(self._on_data_loaded)
        self.loader.marksLoaded.connect(self._on_marks_loaded)
        self.loader.failed.connect(self._on_data_failed)
        self.loader.authenticationFailed.connect(self._on_data_authentication_failed)
        self.loader.needsLocal.connect(self._on_local_file_not_found)
        self.loader.conflictsDetected.connect(self._on_sync_conflicts)
        schedule_service.authenticationFailed.connect(
            self._on_data_authentication_failed
        )
        schedule_service.conflictsDetected.connect(self._on_sync_conflicts)

        auth_manager.login_success.connect(self._on_login_success)
        auth_manager.login_failed.connect(self._on_login_failed)
        auth_manager.request_failed.connect(self._on_request_failed)
        auth_manager.session_expired.connect(self._on_session_expired)
        auth_manager.logged_out.connect(self._on_logged_out)

    def _has_server_url(self) -> bool:
        parsed = urlparse(settings.base_url)
        return bool(parsed.scheme and parsed.netloc)

    def _mark_offline(self) -> None:
        if not self._has_server_url():
            return
        self._offline = True
        if not self._reconnect_timer.isActive():
            self._reconnect_timer.start()

    def _mark_online(self) -> None:
        self._offline = False
        self._reconnect_probing = False
        if self._reconnect_timer.isActive():
            self._reconnect_timer.stop()

    def _probe_reconnect(self) -> None:
        if not self._offline or self._reconnect_probing or not self._has_server_url():
            return
        self._reconnect_probing = True
        worker = NetworkWorker(
            "/health", HTTP.GET, timeout=4.0, skip_auth_refresh=True
        )
        worker_manager.run(
            worker,
            self._on_health_ok,
            self._on_health_error,
        )

    def _on_health_ok(self, response) -> None:
        if not isinstance(response, dict) or response.get("status") != "ok":
            self._reconnect_probing = False
            return
        self._mark_online()
        if (
            self.main_window is not None
            and self._active_role in {AUTH_LEVEL.USER, AUTH_LEVEL.ADMIN, AUTH_LEVEL.OWNER}
        ):
            if self._active_role == AUTH_LEVEL.ADMIN and schedule_service.is_pushing():
                return
            self._load_active_data()
        elif (
            self.login_window is not None
            and self.login_window.isVisible()
            and settings.remember_me
            and settings.refresh_token
            and not self.login_window.login
            and not self.login_window.password
        ):
            auth_manager.try_auto_login()

    def _on_health_error(self, _error) -> None:
        self._reconnect_probing = False

    def start(self):
        has_url = self._has_server_url()
        if has_url and auth_manager.try_auto_login():
            return
        self.show_login()
        if not has_url:
            self.login_window.show_server_link_input()

    def _close_main_window(self):
        self._load_timer.stop()
        if self.main_window is not None:
            window = self.main_window
            self.main_window = None
            window._allow_close = True
            if hasattr(window, "cleanup"):
                window.cleanup()
            window.close()
            window.deleteLater()

    def _on_logged_out(self):
        self._mark_online()
        schedule_service.clear_server_cache()
        self.show_login()

    # --- login window ---
    def show_login(self):
        self.loader.reset()
        self._active_role = None
        self._active_username = ""
        self._close_main_window()
        if self.login_window is None:
            self.login_window = LoginWindow()
            self.login_window.loginRequested.connect(self._on_login_clicked)
            self.login_window.guestRequested.connect(self._on_guest_clicked)
        self.login_window.reset_form()
        self.login_window.set_busy(False)
        self.login_window.show()
        if settings.cooldown > 0:
            self.login_window.set_cooldown(settings.cooldown)

    def _on_login_clicked(self, username, password):
        self.login_window.set_busy(True)
        auth_manager.login(username, password, remember=True)

    def _on_guest_clicked(self, username):
        self._active_role = AUTH_LEVEL.NONE
        settings.remove("auth/role")
        settings.remove("data/semester_params")
        if username:
            settings.username = username
        self._active_username = username or settings.username
        self.show_main()
        self._load_timer.start(100)

    # --- after login ---
    def _on_login_failed(self, message, wait):
        if self.login_window is None:
            self.show_login()
        self.login_window.set_busy(False)
        self.login_window.show_error(message)
        if wait > 0:
            self.login_window.set_cooldown(wait)

    def _on_login_success(self, user):
        self._mark_online()
        if self.login_window:
            self.login_window.set_busy(True)
        self._active_role = self._auth_level(user.get("role", AUTH_LEVEL.USER))
        self._active_username = user.get("username", settings.username)
        self.show_main()
        self._load_timer.start(100)

    # --- data ---
    def _load_active_data(self):
        if self.main_window is None or self._active_role is None:
            return
        token = auth_manager.token if self._active_role in {
            AUTH_LEVEL.USER, AUTH_LEVEL.ADMIN, AUTH_LEVEL.OWNER
        } else ""
        self.main_window.set_busy(True)
        self.loader.load(self._active_role, token)

    def _on_data_loaded(self, data):
        if self._active_role != AUTH_LEVEL.NONE:
            self._mark_online()
        if self.main_window:
            self.main_window.set_busy(False)
            if self._active_role == AUTH_LEVEL.OWNER:
                self.main_window.reload_data(data)
                return
            if self._active_role == AUTH_LEVEL.NONE:
                visible_ids = [ALWAYS_EDITABLE]
            elif self._active_role == AUTH_LEVEL.USER:
                # DataLoader first emits the local schedule and then `/my`.
                # Keeping the fixed local id here hides stale schedules from
                # previous accounts while retaining the user's offline one.
                visible_ids = [ALWAYS_EDITABLE, *data]
            else:  # ADMIN: server schedules only, never the local JSON cache
                visible_ids = list(data)
            self.main_window.reload_data(visible_ids)

    def _on_marks_loaded(self):
        if self.main_window and not self.main_window.owner:
            self.main_window.set_busy(False)
            self.main_window._refresh()

    def _on_local_file_not_found(
        self, reason: str = "missing", has_db_backup: bool = False
    ):
        if self.main_window:
            self.main_window.set_busy(False)
        if reason == "corrupted":
            if has_db_backup:
                note = (
                    "Файл расписания повреждён. Выберите другой файл или нажмите "
                    "«Создать и подтвердить», чтобы восстановить данные из локальной базы"
                )
            else:
                note = (
                    "Файл расписания повреждён. Выберите другой файл или нажмите "
                    "«Создать и подтвердить», чтобы создать новый"
                )
        elif has_db_backup:
            note = (
                "Файл расписания не найден. Введите путь к нему или нажмите "
                "«Создать и подтвердить», чтобы восстановить данные из локальной базы"
            )
        else:
            note = "Файл расписания не найден, введите путь к нему"

        dialog = EnterPath(
            note,
            Mode.FILE,
            "Создать и подтвердить",
            "Выберите путь к файлу",
            settings.schedule_json_path,
            parent=self.main_window,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            result = dialog.get()
            path = result["path"]
            code = result["from"]

            if not path.is_absolute():
                path = APP_DIR / path
            if path.is_dir():
                path = path / "schedule.json"
            elif path.suffix != ".json":
                if path.name in {"", ".", ".."}:
                    path = path / "schedule.json"
                else:
                    path = path.with_suffix(".json")

            settings.schedule_json_path = str(path)

            self.loader.load_local_only(code == 2)
        elif self.main_window:
            self._close_main_window()

    def _load_cached_schedules_offline(self) -> None:
        if self.main_window is None or getattr(self.main_window, "owner", False):
            return
        cached_ids = [
            s.id
            for s in schedule_service.schedules.list_all()
            if s.id != ALWAYS_EDITABLE
        ]
        if self._active_role == AUTH_LEVEL.USER:
            visible = [ALWAYS_EDITABLE, *cached_ids]
            if len(self.main_window._visible_schedule_ids) <= 1 and cached_ids:
                self.main_window.reload_data(visible)
        elif self._active_role == AUTH_LEVEL.ADMIN:
            if not self.main_window._visible_schedule_ids and cached_ids:
                self.main_window.reload_data(cached_ids)

    def _on_data_failed(self, message):
        if self.main_window is not None:
            self.main_window.set_busy(False)
            if self._active_role in {AUTH_LEVEL.USER, AUTH_LEVEL.ADMIN}:
                self._load_cached_schedules_offline()
                self._mark_offline()
            elif self._active_role == AUTH_LEVEL.OWNER:
                self._mark_offline()
        QMessageBox.warning(
            self.main_window,
            "Ошибка загрузки расписания",
            message,
        )

    def _on_request_failed(self, message):
        self._mark_offline()
        if self.main_window is not None:
            parent = self.main_window
            self.main_window.set_busy(False)
        else:
            if self.login_window is None:
                self.show_login()
            self.login_window.set_busy(False)
            parent = self.login_window
        QMessageBox.warning(parent, "Ошибка связи с сервером", message)

    def _on_data_authentication_failed(self, message):
        auth_manager.expire_session(message)

    def _on_sync_conflicts(self, conflicts):
        if not conflicts:
            return
        labels = {
            "schedule": "расписание",
            "group": "группа",
            "lesson": "занятие",
        }
        lines = []
        for conflict in conflicts[:8]:
            label = labels.get(conflict.entity_type, "запись")
            name = conflict.name or conflict.entity_id
            server_payload = conflict.server_payload
            if server_payload.get("deleted"):
                state = " (на сервере удалено)"
            elif server_payload.get("version") is not None:
                state = f" (версия сервера {server_payload['version']})"
            else:
                state = ""
            lines.append(f"• {label}: {name}{state}")
        if len(conflicts) > len(lines):
            lines.append(f"И ещё конфликтов: {len(conflicts) - len(lines)}")
        message = (
            "На сервере изменились записи, которые также изменялись локально. "
            "Неконфликтующие изменения объединены автоматически, а локальные "
            "правки в конфликтующих записях сохранены для проверки. Конфликты:\n\n"
            + "\n".join(lines)
        )
        QMessageBox.warning(
            self.main_window, "Конфликт синхронизации", message
        )

    def _on_session_expired(self, message):
        self._mark_online()
        self.show_login()
        self.login_window.show_error(message)

    # --- main window ---
    def show_main(self):
        if self.main_window is not None:
            self._close_main_window()
        user = auth_manager.user or {}
        role = self._active_role
        if role is None:
            role = self._auth_level(user.get("role", settings.role))
        username = (
            self._active_username
            if self._active_role is not None
            else user.get("username", settings.username)
        )
        if role == AUTH_LEVEL.OWNER:
            self.main_window = OwnerWindow(username)
        else:
            self.main_window = MainWindow(
                schedule_service,
                role,
                username,
            )
        if hasattr(self.main_window, "refreshRequested"):
            self.main_window.refreshRequested.connect(self._load_active_data)
        self.main_window.show()
        self.main_window.set_busy(False)
        if self.login_window:
            self.login_window.hide()

    def shutdown(self):
        self._mark_online()
        worker_manager.cancel_all()

    @staticmethod
    def _auth_level(role):
        if isinstance(role, AUTH_LEVEL):
            return role
        if isinstance(role, int):
            try:
                return AUTH_LEVEL(role)
            except ValueError:
                return AUTH_LEVEL.NONE
        role = str(role).strip().lower()
        named_roles = {
            "none": AUTH_LEVEL.NONE,
            "user": AUTH_LEVEL.USER,
            "admin": AUTH_LEVEL.ADMIN,
            "owner": AUTH_LEVEL.OWNER,
        }
        if role in named_roles:
            return named_roles[role]
        try:
            return AUTH_LEVEL(int(role))
        except (ValueError, TypeError):
            return AUTH_LEVEL.USER
