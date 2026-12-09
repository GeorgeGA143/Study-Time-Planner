import math
import time
from dataclasses import dataclass

from app.core.constants import LOGIN_DELAYS, LOGIN_FAIL_RESET


@dataclass
class _State:
    fails: int = 0
    locked_until: float = 0.0
    last_fail: float = 0.0


_state: dict[str, _State] = {}


def retry_after(key: str) -> int:
    s = _state.get(key)
    return max(0, math.ceil(s.locked_until - time.time())) if s else 0


def register_failure(key: str) -> int:
    now = time.time()
    if len(_state) > 10_000:  # защита от раздувания памяти
        for k in [k for k, v in _state.items() if now - v.last_fail > LOGIN_FAIL_RESET]:
            del _state[k]
    s = _state.setdefault(key, _State())
    if now - s.last_fail > LOGIN_FAIL_RESET:
        s.fails = 0
    s.fails += 1
    s.last_fail = now
    delay = LOGIN_DELAYS[min(s.fails, len(LOGIN_DELAYS)) - 1]
    s.locked_until = now + delay
    return delay


def reset(key: str) -> None:
    _state.pop(key, None)
