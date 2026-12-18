from app.core.constants import HTTP, MAIN_ROUTES
from app.core.settings import settings
from app.network.workers import NetworkWorker, worker_manager
from app.utility.other import parse_error
from PyQt6.QtCore import QObject, pyqtSignal


class AuthManager(QObject):
    login_success = pyqtSignal(dict)
    login_failed = pyqtSignal(str, int)
    request_failed = pyqtSignal(str)
    logged_out = pyqtSignal()
    token_refreshed = pyqtSignal()
    session_expired = pyqtSignal(str)
    rename_result = pyqtSignal(int)
    owner_rename_result = pyqtSignal(bool, str)

    LOGIN_URL = "/auth/login"
    REFRESH_URL = "/auth/refresh"
    LOGOUT_URL = "/auth/logout"
    RENAME_URL = MAIN_ROUTES[0] + "/rename"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._user = None
        self._busy = False
        self._session_generation = 0
        worker_manager.tokenRefreshed.connect(self.token_refreshed.emit)

    @property
    def user(self):
        return self._user

    @property
    def token(self):
        return settings.access_token

    @property
    def is_authenticated(self):
        return bool(settings.access_token)

    def auth_headers(self):
        return {"Authorization": f"Bearer {settings.access_token}"}

    # --- login ---
    def login(self, username, password, remember=False):
        if self._busy:
            return
        self._busy = True
        self._remember = remember
        self._username = username
        gen = self._session_generation

        worker = NetworkWorker(
            self.LOGIN_URL,
            HTTP.POST,
            {"username": username, "password": password},
            headers={"Content-Type": "application/json"},
        )
        worker_manager.run(
            worker,
            lambda response, g=gen: self._on_login_ok(response, g),
            lambda error, g=gen: self._on_login_error(error, g),
        )

    def _on_login_ok(self, response, gen: int | None = None):
        if gen is not None and gen != self._session_generation:
            return
        if not isinstance(response, dict):
            self._busy = False
            self.request_failed.emit("Некорректный ответ сервера при входе.")
            return

        access = response.get("access_token")
    
        if not access:
            self._busy = False
            self.request_failed.emit("Сервер не вернул access_token.")
            return

        settings.access_token = access

        def user_get_success(user):
            if gen is not None and gen != self._session_generation:
                return
            if not isinstance(user, dict):
                settings.remove("auth/access_token")
                self._busy = False
                self.request_failed.emit("Некорректный ответ сервера: данные аккаунта.")
                return
            self._user = {
                "id": user.get("id"),
                "username": user.get("username", "Без имени"),
                "role": user.get("role", "user"),
            }
            if "schedule_id" in user:
                self._user["schedule_id"] = user["schedule_id"]
            settings.username = self._user["username"]
            settings.remember_me = self._remember
            settings.role = self._user["role"]

            if self._remember:
                settings.refresh_token = response.get("refresh_token", "")
            else:
                settings.remove("auth/refresh_token")

            self._busy = False
            self.login_success.emit(self._user)

        worker = NetworkWorker(
            "/auth/me",
            HTTP.GET,
            headers={
                "Authorization": f"Bearer {settings.access_token}"
            }
        )
        worker_manager.run(
            worker,
            user_get_success,
            lambda error, g=gen: self._on_login_error(error, g),
        )

    def _on_login_error(self, error, gen: int | None = None):
        if gen is not None and gen != self._session_generation:
            return
        settings.remove("auth/access_token")
        self._busy = False
        message, wait = parse_error(error)
        status = error.get("status_code") if isinstance(error, dict) else None
        if status in {400, 401, 403, 422, 429}:
            self.login_failed.emit(message, wait)
        else:
            self.request_failed.emit(message)

    # --- auto login ---
    def try_auto_login(self):
        if not settings.remember_me or not settings.refresh_token:
            return False
        self.refresh()
        return True

    # --- refresh ---
    def refresh(self):
        gen = self._session_generation
        worker = NetworkWorker(
            self.REFRESH_URL,
            HTTP.POST,
            {"refresh_token": settings.refresh_token},
        )
        worker_manager.run(
            worker,
            lambda response, g=gen: self._on_refresh_ok(response, g),
            lambda error, g=gen: self._on_refresh_error(error, g),
        )

    def _on_refresh_ok(self, response, gen: int | None = None):
        if gen is not None and gen != self._session_generation:
            return
        if not isinstance(response, dict):
            self._on_refresh_error("Некорректный ответ сервера при обновлении сессии.", gen)
            return
        access = response.get("access_token")
        if not access:
            self._on_refresh_error(
                "Сервер не вернул access_token при обновлении сессии.", gen
            )
            return
        settings.access_token = access
        if response.get("refresh_token"):
            settings.refresh_token = response["refresh_token"]

        if isinstance(response.get("user"), dict):
            self._apply_refreshed_user(response["user"])
            return

        worker = NetworkWorker(
            "/auth/me",
            HTTP.GET,
            headers={"Authorization": f"Bearer {access}"},
        )
        worker_manager.run(
            worker,
            lambda user, g=gen: self._on_refresh_me_ok(user, g),
            lambda error, g=gen: self._on_refresh_error(error, g),
        )

    def _on_refresh_me_ok(self, user, gen: int | None = None):
        if gen is not None and gen != self._session_generation:
            return
        if not isinstance(user, dict):
            self._on_refresh_error(
                "Некорректный ответ сервера: данные аккаунта.", gen
            )
            return
        self._apply_refreshed_user(user)

    def _apply_refreshed_user(self, user: dict):
        self._user = {
            "id": user.get("id"),
            "username": user.get("username", settings.username or "Без имени"),
            "role": user.get("role", settings.role or "user"),
        }
        if "schedule_id" in user:
            self._user["schedule_id"] = user["schedule_id"]
        settings.username = self._user["username"]
        settings.role = self._user["role"]
        self.token_refreshed.emit()
        self.login_success.emit(self._user)

    def _on_refresh_error(self, message, gen: int | None = None):
        if gen is not None and gen != self._session_generation:
            return
        self._busy = False
        error = message
        message, _ = parse_error(error)
        status = error.get("status_code") if isinstance(error, dict) else None
        if status in {400, 401, 403}:
            self.expire(message)
        else:
            self.request_failed.emit(message)

    def expire(self, message: str) -> None:
        self._clear_session()
        self.session_expired.emit(message)

    def _rename_error(self, error):
        if isinstance(error, dict) and error.get("status_code") == 401:
            self.expire(parse_error(error)[0])
        else:
            self.rename_result.emit(2)

    def request_rename(self, new_username: str):
        def rename_accepted(response):
            nonlocal new_username
            if response.get("allow"):
                worker = NetworkWorker(
                    self.RENAME_URL,
                    HTTP.POST,
                    {"username": new_username},
                    headers={
                        "Authorization": f"Bearer {settings.access_token}",
                        "Content-Type": "application/json",
                    },
                )
                worker_manager.run(
                    worker,
                    lambda _: self.rename_result.emit(0),
                    self._rename_error
                )
            else:
                self.rename_result.emit(1)

        worker = NetworkWorker(
            self.RENAME_URL,
            HTTP.GET,
            headers={"Authorization": f"Bearer {settings.access_token}"},
        )
        worker_manager.run(
            worker, rename_accepted,
            self._rename_error
        )

    def rename_owner(self, new_username: str):
        new_username = new_username.strip()
        if not settings.access_token:
            self.owner_rename_result.emit(False, "Нет токена авторизации.")
            return

        def send_patch(user_id: str):
            worker = NetworkWorker(
                f"{MAIN_ROUTES[0]}/{user_id}",
                HTTP.PATCH,
                {"username": new_username},
                headers={
                    "Authorization": f"Bearer {settings.access_token}",
                    "Content-Type": "application/json",
                },
            )

            def on_patched(response):
                updated = (
                    response.get("username", new_username)
                    if isinstance(response, dict)
                    else new_username
                )
                settings.username = updated
                if isinstance(self._user, dict):
                    self._user["id"] = (
                        response.get("id", user_id)
                        if isinstance(response, dict)
                        else user_id
                    )
                    self._user["username"] = updated
                self.owner_rename_result.emit(True, updated)

            def on_patch_error(error):
                status = error.get("status_code") if isinstance(error, dict) else None
                if status == 401:
                    self.expire(parse_error(error)[0])
                    return
                if status == 409:
                    message = "Это имя пользователя уже занято"
                elif status == 422:
                    message = "Некорректное имя пользователя"
                else:
                    message = "Ошибка соединения, попробуйте позже"
                self.owner_rename_result.emit(False, message)

            worker_manager.run(worker, on_patched, on_patch_error)

        user_id = self._user.get("id") if isinstance(self._user, dict) else None
        if user_id:
            send_patch(str(user_id))
            return

        def on_me(user):
            if not isinstance(user, dict) or not user.get("id"):
                self.owner_rename_result.emit(False, "Не удалось определить аккаунт")
                return
            if isinstance(self._user, dict):
                self._user["id"] = user["id"]
            else:
                self._user = {
                    "id": user["id"],
                    "username": user.get("username", settings.username),
                    "role": user.get("role", settings.role),
                }
            send_patch(str(user["id"]))

        worker = NetworkWorker(
            "/auth/me",
            HTTP.GET,
            headers=self.auth_headers(),
        )
        worker_manager.run(
            worker,
            on_me,
            lambda _: self.owner_rename_result.emit(
                False, "Ошибка соединения, попробуйте позже"
            ),
        )

    # --- logout ---
    def change_server(self, url: str) -> None:
        if settings.base_url != url:
            self._clear_session(clear_username=True)
            settings.base_url = url

    def logout(self):
        refresh_token = settings.refresh_token
        if settings.access_token and refresh_token:
            worker = NetworkWorker(
                self.LOGOUT_URL,
                HTTP.POST,
                {"refresh_token": refresh_token},
            )
            worker_manager.run(worker, on_error=self._on_logout_error)
        self._clear_session(clear_username=True)
        self.logged_out.emit()

    def _clear_session(self, *, clear_username: bool = False):
        self._session_generation += 1
        worker_manager.reset_session()
        self._busy = False
        self._user = None
        settings.remove("auth/access_token")
        settings.remove("auth/refresh_token")
        settings.remove("auth/role")
        settings.remove("auth/remember_me")
        settings.remove("auth/rename_request_timeout")
        settings.remove("data/semester_params")
        if clear_username:
            settings.remove("auth/username")

    def _on_logout_error(self, error):
        message, _ = parse_error(error)
        self.request_failed.emit(message)


auth_manager = AuthManager()
