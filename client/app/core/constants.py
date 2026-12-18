import os
from enum import IntEnum
from hashlib import sha256
from pathlib import Path

from platformdirs import user_data_path, user_desktop_path

RENAME_TIMEOUT = 10000


def _writable_dir(preferred: Path, fallback_subdir: str) -> Path:
    if preferred.exists() and os.access(preferred, os.W_OK):
        return preferred
    fallback = user_data_path("Study Time Planner", "GeraDev") / fallback_subdir
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


# Directories
APP_DIR: Path = Path(__file__).resolve().parents[2]
DEFAULT_SCHEDULE_JSON_PATH: Path = (
    user_desktop_path().expanduser().resolve() / "schedule.json"
)

STYLES_PATH: Path = APP_DIR / "app" / "styles"
ASSETS_PATH: Path = APP_DIR / "app" / "assets"
DB_PATH: Path = APP_DIR / "app" / "database"
# Принудительно заданный сервер не должен использовать кэш и сессию другого сервера.
API_URL = os.getenv("STUDY_TIME_PLANNER_API_URL", "").strip().rstrip("/")
SERVER_PROFILE = sha256(API_URL.encode()).hexdigest()[:16] if API_URL else ""
DB_SAVE_PATH = _writable_dir(DB_PATH, "database") / (
    f"data-{SERVER_PROFILE}.db" if SERVER_PROFILE else "data.db"
)
THEMES_PATH: Path = _writable_dir(ASSETS_PATH / "themes", "themes")
BASE_THEME = STYLES_PATH / "base_theme.qss"

# App data
WEEK_PARITY = (
    ("all", "Все"),
    ("odd", "Нечет."),
    ("even", "Чет.")
)
DAYS: tuple[tuple[str, str], ...] = (
    ("monday", "Пн"),
    ("tuesday", "Вт"),
    ("wednesday", "Ср"),
    ("thursday", "Чт"),
    ("friday", "Пт"),
    ("saturday", "Сб"),
    ("sunday", "Вс"),
)
LOGIN_LABELS: tuple[str, ...] = (
    "Введите свой логин и пароль для входа:",
    "Введите логин и пароль!",
    "Введен неправильный логин или пароль!",
    "Слишком много попыток входа! Попробуйте позже",
    "Вы успешно вошли в аккаунт!"
)

NO_GROUP = "Не привязан"
ALWAYS_EDITABLE = "*my*"
MAIN_ROUTES = ("/accounts", "/schedules")


# Enums
class HTTP(IntEnum):
    GET = 0
    POST = 1
    PATCH = 2
    DELETE = 3
    PUT = 4


class AUTH_LEVEL(IntEnum):
    NONE = 0
    USER = 1
    ADMIN = 2
    OWNER = 3
