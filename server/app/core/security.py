from __future__ import annotations

import base64
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt  # pip install pyjwt

from app.core.config import settings
from app.core.constants import (
    ACCESS_TOKEN_TTL_MIN,
    JWT_ALGORITHM,
    JWT_ISSUER,
    REFRESH_TOKEN_TTL_DAYS,
    Role,
    TokenType,
)

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1
_SCRYPT_MAXMEM = 128 * _SCRYPT_N * _SCRYPT_R * 2  # запас по памяти


class TokenError(Exception):
    """Невалидный, просроченный или не тот тип токена."""


# ---------- passwords ----------
def _b64e(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(
        password.encode(), salt=salt,
        n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM, dklen=32,
    )
    # формат: scrypt$n$r$p$salt$hash (параметры внутри, можно менять в будущем)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        algo, n, r, p, salt, dk = hashed.split("$")
        if algo != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        expected = base64.b64decode(dk)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt),
            n=n, r=r, p=p, maxmem=128 * n * r * 2, dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# ---------- jwt (без изменений, кроме decode: добавили exp в ответ) ----------
def _create_token(user_id: str, role: Role, token_type: TokenType,
                  ttl: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id, "role": role.value, "type": token_type.value,
        "iss": JWT_ISSUER, "iat": now, "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def create_access_token(user_id: str, role: Role) -> str:
    return _create_token(user_id, role, TokenType.ACCESS,
                         timedelta(minutes=ACCESS_TOKEN_TTL_MIN))


def create_refresh_token(user_id: str, role: Role) -> str:
    return _create_token(user_id, role, TokenType.REFRESH,
                         timedelta(days=REFRESH_TOKEN_TTL_DAYS))


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "sub", "type", "jti"]},
        )
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e
    if payload["type"] != expected_type.value:
        raise TokenError("Wrong token type")
    return payload