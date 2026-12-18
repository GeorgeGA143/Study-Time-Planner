from datetime import date
from pathlib import Path

from PyQt6.QtCore import QSettings

from app.core.constants import API_URL, AUTH_LEVEL, DEFAULT_SCHEDULE_JSON_PATH, SERVER_PROFILE


def academic_year_start(today: date) -> date:
    year = today.year if today.month >= 9 else today.year - 1
    return date(year, 9, 1)


class Settings:
    ORG = "GeraDev"
    APP = "Study Time Planner"

    def __init__(self):
        self._qs = QSettings(self.ORG, self.APP)

    @staticmethod
    def _key(key: str) -> str:
        if SERVER_PROFILE and (key.startswith("auth/") or key == "data/semester_params"):
            return f"servers/{SERVER_PROFILE}/{key}"
        return key

    def get(self, key, default=None, type=None):
        key = self._key(key)
        if type is not None:
            return self._qs.value(key, default, type=type)
        return self._qs.value(key, default)

    def set(self, key, value):
        self._qs.setValue(self._key(key), value)
        self._qs.sync()

    def remove(self, key):
        self._qs.remove(self._key(key))
        self._qs.sync()

    def clear(self):
        self._qs.clear()
        self._qs.sync()

    def contains(self, key):
        return self._qs.contains(self._key(key))

    @property
    def base_url(self):
        return API_URL or self.get("data/url", "", str).strip().rstrip("/")

    @base_url.setter
    def base_url(self, new_url: str):
        self.set("data/url", new_url)

    # --- AUTH ---
    @property
    def cooldown(self):
        return self.get("auth/cooldown", 0, type=int)

    @cooldown.setter
    def cooldown(self, secs):
        self.set("auth/cooldown", int(secs))

    @property
    def access_token(self):
        return self.get("auth/access_token", '', str)

    @access_token.setter
    def access_token(self, value):
        self.set("auth/access_token", value)

    @property
    def refresh_token(self):
        return self.get("auth/refresh_token", "")

    @refresh_token.setter
    def refresh_token(self, value):
        self.set("auth/refresh_token", value)

    @property
    def username(self):
        return self.get("auth/username", "")

    @username.setter
    def username(self, value):
        self.set("auth/username", value)

    @property
    def role(self):
        return self.get("auth/role", AUTH_LEVEL.NONE)

    @role.setter
    def role(self, value: AUTH_LEVEL):
        self.set("auth/role", value)

    @property
    def remember_me(self):
        return self.get("auth/remember_me", False, type=bool)

    @remember_me.setter
    def remember_me(self, value):
        self.set("auth/remember_me", bool(value))

    @property
    def rename_request_timeout(self):
        return self.get("auth/rename_request_timeout", -1.0, type=float)

    @rename_request_timeout.setter
    def rename_request_timeout(self, timestamp: float):
        self.set("auth/rename_request_timeout", float(timestamp))

    @property
    def semester_params(self):
        fallback = {"tz": "", "start": academic_year_start(date.today())}
        value = self.get("data/semester_params", fallback)
        if not self.get("auth/role") or not isinstance(value, dict):
            return fallback
        result = dict(fallback)
        result.update(value)

        if isinstance(result["start"], str):
            try:
                result["start"] = date.fromisoformat(result["start"])
            except ValueError:
                result["start"] = fallback["start"]
        if not isinstance(result["start"], date):
            result["start"] = fallback["start"]
        return result

    @semester_params.setter
    def semester_params(self, data: dict):
        value = dict(data)
        if isinstance(value.get("start"), date):
            value["start"] = value["start"].isoformat()
        self.set("data/semester_params", value)

    # --- WINDOW ---
    @property
    def geometry(self):
        return self.get("window/geometry")

    @geometry.setter
    def geometry(self, value):
        self.set("window/geometry", value)

    @property
    def weekend_hide(self):
        return self.get("data/weekend_hide", {})

    @weekend_hide.setter
    def weekend_hide(self, value: dict[str, bool]):
        self.set("data/weekend_hide", value)

    @property
    def theme(self):
        return self.get("ui/theme", "No Theme")

    @theme.setter
    def theme(self, value: str):
        self.set("ui/theme", value)

    @property
    def dark_bit(self):
        return self.get("ui/dark_bit", False, bool)

    @dark_bit.setter
    def dark_bit(self, bit: bool):
        self.set("ui/dark_bit", bit)

    @property
    def schedule_json_path(self) -> Path:
        value = self.get("data/schedule_json_path", DEFAULT_SCHEDULE_JSON_PATH)
        return Path(value) if value else DEFAULT_SCHEDULE_JSON_PATH

    @schedule_json_path.setter
    def schedule_json_path(self, value: Path | str):
        self.set("data/schedule_json_path", str(value))


settings = Settings()
