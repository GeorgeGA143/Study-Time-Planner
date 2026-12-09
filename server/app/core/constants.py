import os
from enum import Enum
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "database"))
# DATABASE_DIR = BASE_DIR / "database"
SCHEDULES_DIR = DATABASE_DIR / "schedules"
ACCOUNTS_DIR = DATABASE_DIR / "accounts"
ATTENDANCE_DIR = DATABASE_DIR / "attendance"

# задержка после N-й неудачи; дальше повторяется последнее значение
LOGIN_DELAYS = (0, 0, 30, 60, 300, 900)
LOGIN_FAIL_RESET = 3600  # сек без ошибок, после этого счётчик обнуляется   

META_FILENAME = "meta.json"
DATA_FILENAME = "data.json"


class Role(str, Enum):
    USER = "user"
    ADMIN = "admin"
    OWNER = "owner"


# Иерархия: больше число = больше прав
ROLE_LEVEL = {Role.USER: 1, Role.ADMIN: 2, Role.OWNER: 3}

class TokenType(str, Enum):
    ACCESS = "access"
    REFRESH = "refresh"


ACCESS_TOKEN_TTL_MIN = 15
REFRESH_TOKEN_TTL_DAYS = 30
JWT_ALGORITHM = "HS256"
JWT_ISSUER = "schedule-server"