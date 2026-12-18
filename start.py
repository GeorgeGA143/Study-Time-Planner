from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
CLIENT_DIR = ROOT_DIR / "client"
CLIENT_ENTRY = CLIENT_DIR / "main.py"
SERVER_DIR = ROOT_DIR / "server"
SERVER_LAUNCH = SERVER_DIR / "launch.py"

BUILD_DIR = ROOT_DIR / "build" / "pyinstaller"
DIST_DIR = ROOT_DIR / "dist"
APP_NAME = "Study Time Planner"


def _ask_client_action() -> str:
    print("1. Собрать клиент\n2. Запустить клиент\n3. Пропустить клиент"
          "\n4. Запустить сервер и клиент")
    choices = {"1": "compile", "2": "run", "3": "cancel", "4": "both", "": "cancel"}
    while True:
        choice = input("Выберите действие [3]: ").strip()
        if choice in choices:
            return choices[choice]


def _ask_yes_no(prompt: str) -> bool:
    while True:
        choice = input(f"{prompt} [д/Н]: ").strip().lower()
        if choice in {"1", "да", "д", "yes", "y"}:
            return True
        if choice in {"", "2", "нет", "н", "no", "n"}:
            return False


def _venv_python(base_dir: Path) -> Path | None:
    candidates = (
        base_dir / ".venv" / "bin" / "python",
        base_dir / ".venv" / "Scripts" / "python.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _python(directory: Path) -> Path:
    return _venv_python(directory) or _venv_python(ROOT_DIR) or Path(sys.executable)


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

    python = _python(CLIENT_DIR)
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


def launch_client(api_url: str | None = None) -> int:
    env = os.environ.copy()
    if api_url:
        env["STUDY_TIME_PLANNER_API_URL"] = api_url
    print("Запуск клиента…", flush=True)
    return subprocess.run(
        [_python(CLIENT_DIR), CLIENT_ENTRY], cwd=CLIENT_DIR, env=env,
    ).returncode


def launch_server(server_args: list[str]) -> int:
    return subprocess.run(
        [_python(SERVER_DIR), SERVER_LAUNCH, *server_args], cwd=SERVER_DIR,
    ).returncode


def _local_address(host: str, port: int) -> tuple[str, str]:
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    authority = f"[{host}]" if ":" in host else host
    return host, f"http://{authority}:{port}"


def _ready(host: str, port: int) -> bool:
    connection = http.client.HTTPConnection(host, port, timeout=0.5)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read(1024)) == {"status": "ok"}
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()


def _stop_server(server: subprocess.Popen) -> None:
    if server.poll() is not None:
        return
    try:
        if os.name == "nt":
            server.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            server.terminate()
        server.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        server.kill()
        server.wait()


def launch_both(server_args: list[str], host: str, port: int) -> int:
    host, url = _local_address(host, port)
    if _ready(host, port):
        print(f"По адресу {url} уже работает сервер. Выберите другой порт.")
        return 1
    # Ввод данных владельца при первом запуске не ограничен таймером готовности.
    code = launch_server([*server_args, "--init-only"])
    if code:
        return code
    print(f"Запуск сервера на {url}…", flush=True)
    runtime_args = [arg for arg in server_args if not arg.startswith("--owner-")]
    server = subprocess.Popen(
        [_python(SERVER_DIR), SERVER_LAUNCH, *runtime_args],
        cwd=SERVER_DIR,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if server.poll() is not None:
                print("Сервер завершился до запуска клиента.")
                return server.returncode or 1
            if _ready(host, port):
                return launch_client(url)
            time.sleep(0.2)
        print(f"Сервер не ответил за 30 секунд ({url}/health).")
        return 1
    finally:
        _stop_server(server)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Study Time Planner. Без команды открывается меню.")
    parser.add_argument("mode", nargs="?", choices=("both", "client", "server", "build"))
    parser.add_argument("--host", help="адрес сервера (по умолчанию 127.0.0.1)")
    parser.add_argument("--port", type=int, help="порт сервера (по умолчанию 8000)")
    parser.add_argument("--reload", action="store_true", help="перезапуск сервера при изменениях")
    parser.add_argument("--owner-username", help="имя владельца для первой настройки")
    parser.add_argument("--owner-password", help="пароль владельца для первой настройки")
    args = parser.parse_args(argv)
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("порт должен быть от 1 до 65535")
    server_args = []
    if args.host:
        server_args.extend(["--host", args.host])
    if args.port:
        server_args.extend(["--port", str(args.port)])
    if args.reload:
        server_args.append("--reload")
    if args.owner_username is not None:
        server_args.append(f"--owner-username={args.owner_username}")
    if args.owner_password is not None:
        server_args.append(f"--owner-password={args.owner_password}")
    if args.mode in {"client", "build"} and server_args:
        parser.error("параметры сервера доступны только для server и both")

    try:
        mode = args.mode
        if mode is None:
            action = _ask_client_action()
            if action == "run":
                mode = "client"
            elif action == "both":
                mode = "both"
            else:
                if action == "compile" and not compile_client():
                    return 1
                if not _ask_yes_no("Запустить сервер?"):
                    return 0
                mode = "server"

        if mode == "build":
            return 0 if compile_client() else 1
        if mode == "client":
            return launch_client()
        if mode == "server":
            return launch_server(server_args)
        return launch_both(server_args, args.host or "127.0.0.1", args.port or 8000)
    except (KeyboardInterrupt, EOFError):
        print("\nОперация отменена.")
        return 130
    except OSError as error:
        print(f"Ошибка запуска: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(main())
