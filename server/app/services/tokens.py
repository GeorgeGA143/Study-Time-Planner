from datetime import datetime, timezone

from app.models.auth import TokenPair

from app.core.constants import ACCOUNTS_DIR, TokenType
from app.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.models.account import Account
from app.services import accounts
from app.services.storage import update_json

FILE = ACCOUNTS_DIR / "refresh_tokens.json"   # {jti: {user_id, exp}}


def _purge(db: dict) -> None:
    now = datetime.now(timezone.utc).timestamp()
    for jti in [j for j, r in db.items() if r["exp"] < now]:
        del db[jti]


async def issue_pair(acc: Account) -> TokenPair:
    refresh = create_refresh_token(acc.id, acc.role)
    p = decode_token(refresh, TokenType.REFRESH)

    def op(db: dict) -> None:
        _purge(db)
        db[p["jti"]] = {"user_id": acc.id, "exp": p["exp"]}

    await update_json(FILE, op, {})
    return TokenPair(access_token=create_access_token(acc.id, acc.role),
                     refresh_token=refresh)


async def rotate(refresh_token: str) -> TokenPair:
    p = decode_token(refresh_token, TokenType.REFRESH)

    def op(db: dict) -> bool:
        _purge(db)
        return db.pop(p["jti"], None) is not None

    if not await update_json(FILE, op, {}):
        raise TokenError("Refresh token revoked")
    acc = await accounts.get_by_id(p["sub"])
    if not acc or not acc.is_active:
        raise TokenError("Account unavailable")
    return await issue_pair(acc)   # роль берётся из БД, не из старого токена


async def logout(refresh_token: str) -> None:
    try:
        p = decode_token(refresh_token, TokenType.REFRESH)
    except TokenError:
        return   # уже невалиден, ок
    await update_json(FILE, lambda db: db.pop(p["jti"], None), {})


async def revoke_all(user_id: str) -> None:
    """Вызывать при смене пароля, деактивации или удалении аккаунта."""
    def op(db: dict) -> None:
        for j in [j for j, r in db.items() if r["user_id"] == user_id]:
            del db[j]
    await update_json(FILE, op, {})