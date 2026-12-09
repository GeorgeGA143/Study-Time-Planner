from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.constants import ROLE_LEVEL, Role, TokenType
from app.core.security import TokenError, decode_token
from app.models.account import Account
from app.services import accounts

_bearer = HTTPBearer()


async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
) -> Account:
    try:
        p = decode_token(creds.credentials, TokenType.ACCESS)
    except TokenError:
        raise HTTPException(401, "Invalid token")
    acc = await accounts.get_by_id(p["sub"])   # роль и статус берём из БД
    
    if not acc or not acc.is_active:
        raise HTTPException(401, "Account unavailable")
    return acc


def require_role(min_role: Role):
    async def dep(acc: Account = Depends(get_current_user)) -> Account:
        if ROLE_LEVEL[acc.role] < ROLE_LEVEL[min_role]:
            raise HTTPException(403, "Forbidden")
        return acc
    return dep

