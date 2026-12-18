from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent
ENV_PATH = ROOT_DIR / ".env"

_USERNAME = re.compile(r"^[ A-Za-zА-Яа-яЁё0-9_.-]{3,32}$")
_REQUIRED = ("JWT_SECRET", "OWNER_LOGIN", "OWNER_PASSWORD")
PASSWORD_MIN, PASSWORD_MAX = 8, 128


class Cancelled(Exception):
    """Пользователь отменил ввод."""


# ---------- .env ----------

def _parse_env(path: Path) -> dict[str, str]:
    # Не подставлять переменные окружения в пароли вида ${...}.
    return {k: v for k, v in dotenv_values(path, interpolate=False).items() if v is not None}


def _env_is_complete(env: dict[str, str]) -> bool:
    if not all(env.get(k) for k in _REQUIRED):
        return False
    if not _USERNAME.fullmatch(env["OWNER_LOGIN"].strip()):
        return False
    return PASSWORD_MIN <= len(env["OWNER_PASSWORD"]) <= PASSWORD_MAX


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _write_env(path: Path, values: dict[str, str]) -> None:
    content = "".join(f"{k}={_quote(v)}\n" if k != "DEBUG" else f"{k}={v}\n"
                      for k, v in values.items())
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ---------- ввод ----------

def _ask_username(preset: str | None) -> str:
    username = (preset or "").strip()
    while not _USERNAME.fullmatch(username):
        if username:
            print("Имя: 3–32 символа, буквы, цифры, пробел, _ . -")
        username = input("Имя владельца (3–32 символа): ").strip()
    return username


def _ask_password(preset: str | None) -> str:
    password = preset or ""
    while True:
        if PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
            if preset and password == preset:
                return password
            if getpass.getpass("Повторите пароль: ") == password:
                return password
            print("Пароли не совпадают.")
        elif password:
            print(f"Пароль должен содержать от {PASSWORD_MIN} до {PASSWORD_MAX} символов.")
        password = getpass.getpass(f"Пароль владельца ({PASSWORD_MIN}–{PASSWORD_MAX} символов): ")
        preset = None


def _ask_debug() -> bool:
    while True:
        answer = input("Запустить в режиме отладки? [y/N]: ").strip().lower()
        if answer in ("", "n", "no", "н", "нет"):
            return False
        if answer in ("y", "yes", "д", "да"):
            return True
        print("Введите y или n.")


def _init_env(args: argparse.Namespace, env: dict[str, str]) -> None:
    print("Файл .env отсутствует или неполный — выполняется инициализация.")
    try:
        username = _ask_username(args.owner_username or env.get("OWNER_LOGIN"))
        password = _ask_password(args.owner_password or env.get("OWNER_PASSWORD"))
        if env.get("DEBUG", "").lower() in ("true", "false"):
            debug = env["DEBUG"].lower() == "true"
        else:
            debug = _ask_debug() if sys.stdin.isatty() else False
    except (KeyboardInterrupt, EOFError):
        print()
        raise Cancelled
    _write_env(ENV_PATH, {
        **env,
        "JWT_SECRET": env.get("JWT_SECRET") or secrets.token_urlsafe(64),
        "OWNER_LOGIN": username,
        "OWNER_PASSWORD": password,
        "DEBUG": "true" if debug else "false",
    })
    print(f"Сохранено: {ENV_PATH}")


# ---------- запуск ----------

def main() -> int:
    parser = argparse.ArgumentParser(description="Запуск Schedule Server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="перезапуск при изменении кода")
    parser.add_argument("--owner-username", help="имя владельца для первичной настройки")
    parser.add_argument("--owner-password", help="пароль владельца для первичной настройки")
    parser.add_argument("--init-only", action="store_true", help="только настроить .env")
    args = parser.parse_args()

    env = _parse_env(ENV_PATH)
    effective = {key: os.getenv(key, env.get(key, "")) for key in _REQUIRED}
    try:
        if not _env_is_complete(effective):
            _init_env(args, env)
            env = _parse_env(ENV_PATH)
    except Cancelled:
        print("Инициализация отменена.")
        return 130

    if args.init_only:
        return 0

    # Явно подгружаем .env в окружение (не перезаписывая уже заданные переменные)
    for key, value in env.items():
        os.environ.setdefault(key, value)

    sys.path.insert(0, str(ROOT_DIR))
    import uvicorn

    try:
        if args.reload:
            uvicorn.run("app.main:app", host=args.host, port=args.port,
                        reload=True, app_dir=str(ROOT_DIR))
        else:
            from app.main import app
            uvicorn.run(app, host=args.host, port=args.port)
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
