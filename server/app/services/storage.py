import asyncio
import json
import os
import re
import tempfile
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

_locks: dict[str, asyncio.Lock] = {}
_SAFE_ID = re.compile(r"\w[\w.:-]{0,99}")


def get_lock(path: Path) -> asyncio.Lock:
    key = str(path)
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


def drop_lock(path: Path) -> None:
    _locks.pop(str(path), None)


def _acquire_flock(lock_path: Path) -> int:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _release_flock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@asynccontextmanager
async def file_lock(path: Path) -> AsyncIterator[None]:
    """Serialize access both across coroutines and across OS processes."""
    async with get_lock(path):
        if fcntl is None:
            yield
            return
        lock_path = path.parent / f".{path.name}.lock"
        fd = await asyncio.to_thread(_acquire_flock, lock_path)
        try:
            yield
        finally:
            await asyncio.to_thread(_release_flock, fd)


def safe_name(raw_id: str) -> str:
    """Валидирует ID и делает его пригодным для имени файла."""
    if not isinstance(raw_id, str) or not _SAFE_ID.fullmatch(raw_id) or ".." in raw_id:
        raise ValueError("Invalid id")
    # '~' нет в алфавите ID, поэтому коллизий 'a:b' vs 'a_b' не будет
    return raw_id.replace(":", "~")


def ensure_within(base: Path, path: Path) -> Path:
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError("Invalid path")
    return path


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return default


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)  # атомарно
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


async def read_json(path: Path, default: Any = None) -> Any:
    return await asyncio.to_thread(_read, path, default)


async def write_json(path: Path, data: Any) -> None:
    async with get_lock(path):
        await asyncio.to_thread(_write, path, data)


async def write_json_nolock(path: Path, data: Any) -> None:
    await asyncio.to_thread(_write, path, data)


async def update_json(path: Path, fn: Callable[[Any], Any], default: Any) -> Any:
    """read-modify-write под локом. fn мутирует data и возвращает результат."""
    async with get_lock(path):
        data = await asyncio.to_thread(_read, path, default)
        result = fn(data)
        await asyncio.to_thread(_write, path, data)
        return result
