from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        extra="ignore",
    )

    jwt_secret: str                      # обязателен, без дефолта!
    owner_login: str | None = None       # для первичного создания владельца
    owner_password: str | None = None
    debug: bool = False

    @field_validator("debug", mode="before")
    @classmethod
    def parse_debug(cls, value):
        """Do not let a generic host `DEBUG=release` break server startup."""
        if isinstance(value, str) and value.lower() not in {
            "1", "true", "yes", "on", "0", "false", "no", "off",
        }:
            return False
        return value


settings = Settings()
