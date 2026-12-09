from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
CLIENT_DIR = ROOT_DIR / "client"
CLIENT_ENTRY = CLIENT_DIR / "main.py"
SERVER_DIR = ROOT_DIR / "server"
SERVER_LAUNCH = SERVER_DIR / "launch.py"

BUILD_DIR = ROOT_DIR / "build" / "pyinstaller"
DIST_DIR = ROOT_DIR / "dist"
APP_NAME = "Study Time Planner"


def _venv_python(base_dir: Path) -> Path | None:
    candidates = (
        base_dir / ".venv" / "bin" / "python",
        base_dir / ".venv" / "Scripts" / "python.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _client_python() -> Path:
    return (
        _venv_python(CLIENT_DIR)
        or _venv_python(ROOT_DIR)
        or Path(sys.executable)
    )


def _server_python() -> Path:
    return (
        _venv_python(SERVER_DIR)
        or _venv_python(ROOT_DIR)
        or Path(sys.executable)
    )


def _ask_yes_no(prompt: str, default: bool = False) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        answer = input(f"{prompt} {hint}: ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes", "д", "да"):
            return True
        if answer in ("n", "no", "н", "нет"):
            return False
        print("Введите y (да) или n (нет).")


def _ask_client_action() -> str:
    print("Клиент:")
    print("  1. Скомпилировать")
    print("  2. Запустить")
    print("  3. Отмена")
    while True:
        answer = input("Выберите действие для клиента [1/2/3] (по умолчанию 3): ").strip().lower()
        if answer in ("", "3", "c", "cancel", "о", "отмена"):
            return "cancel"
        if answer in ("1", "b", "build", "compile", "к", "компилировать", "скомпилировать"):
            return "compile"
        if answer in ("2", "r", "run", "start", "launch", "з", "запустить"):
            return "run"
        print("Введите 1 (компилировать), 2 (запустить) или 3 (отмена).")


def _has_module(python: Path, module_name: str) -> bool:
    result = subprocess.run(
        [str(python), "-c", f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({module_name!r}) else 1)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def compile_client() -> bool:
    if not CLIENT_ENTRY.is_file():
        print(f"Ошибка: не найден входной файл клиента: {CLIENT_ENTRY}")
        return False

    python = _client_python()
    if not _has_module(python, "PyInstaller"):
        print(
            "Ошибка: PyInstaller не установлен в окружении "
            f"({python}). Установите его командой:\n"
            f'  "{python}" -m pip install pyinstaller'
        )
        return False

    sep = os.pathsep
    data_entries = [
        (CLIENT_DIR / "app" / "styles", "app/styles"),
        (CLIENT_DIR / "app" / "database" / "sql.schema", "app/database"),
    ]
    themes_src = CLIENT_DIR / "app" / "assets" / "themes"
    if themes_src.is_dir() and any(themes_src.iterdir()):
        data_entries.append((themes_src, "app/assets/themes"))

    cmd = [
        str(python),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--paths",
        str(CLIENT_DIR),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--collect-data",
        "tzdata",
    ]
    for src, dest in data_entries:
        if src.exists():
            cmd.extend(["--add-data", f"{src}{sep}{dest}"])
    cmd.append(str(CLIENT_ENTRY))

    print(f"Запуск компиляции клиента ({python})...")
    result = subprocess.run(cmd, cwd=ROOT_DIR)
    if result.returncode != 0:
        print(f"Ошибка компиляции клиента (код возврата: {result.returncode}).")
        return False

    # PyInstaller не копирует пустые каталоги; гарантируем папку тем в сборке.
    bundled_themes = DIST_DIR / APP_NAME / "_internal" / "app" / "assets" / "themes"
    bundled_themes.mkdir(parents=True, exist_ok=True)

    print(f"Клиент успешно скомпилирован: {DIST_DIR / APP_NAME}")
    return True


def launch_client() -> int:
    if not CLIENT_ENTRY.is_file():
        print(f"Ошибка: не найден входной файл клиента: {CLIENT_ENTRY}")
        return 1

    python = _client_python()
    print(f"Запуск клиента ({CLIENT_ENTRY})...")
    try:
        result = subprocess.run(
            [str(python), str(CLIENT_ENTRY)],
            cwd=CLIENT_DIR,
        )
        return result.returncode
    except KeyboardInterrupt:
        print("\nКлиент остановлен.")
        return 0


def launch_server(server_args: list[str]) -> int:
    if not SERVER_LAUNCH.is_file():
        print(f"Ошибка: не найден файл запуска сервера: {SERVER_LAUNCH}")
        return 1

    python = _server_python()
    print(f"Запуск сервера ({SERVER_LAUNCH})...")
    try:
        result = subprocess.run(
            [str(python), str(SERVER_LAUNCH), *server_args],
            cwd=SERVER_DIR,
        )
        return result.returncode
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
        return 0


def main(argv: list[str] | None = None) -> int:
    extra_args = list(sys.argv[1:] if argv is None else argv)
    try:
        client_action = _ask_client_action()
        if client_action == "compile":
            compile_client()
        elif client_action == "run":
            return launch_client()

        if _ask_yes_no("Запустить сервер?", default=False):
            return launch_server(extra_args)
    except (KeyboardInterrupt, EOFError):
        print("\nОперация отменена.")
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
