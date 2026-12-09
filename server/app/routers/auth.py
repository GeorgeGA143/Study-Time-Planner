from app.core.deps import get_current_user
from app.core.security import TokenError
from app.models.account import Account, AccountPublic
from app.models.auth import LoginRequest, RefreshRequest, TokenPair
from app.services import accounts, throttle, tokens
from app.services.errors import ServiceError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse


def _resp(status: int, detail: str, wait: int) -> JSONResponse:
    headers = {"Retry-After": str(wait)} if wait else None
    return JSONResponse({"detail": detail, "retry_after": wait},
                        status_code=status, headers=headers)


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(body: LoginRequest):
    username = body.username.strip().lower()
    # Rate-limit the account, not a username/password combination: otherwise
    # an attacker can bypass the lock by changing the password on every try.
    key = username
    if wait := throttle.retry_after(key):
        return _resp(429, "Too many attempts", wait)
    try:
        result = await accounts.authenticate(username, body.password)
    except ServiceError:
        return JSONResponse({"detail": "Service unavailable"}, status_code=503)

    if not result:
        wait = throttle.register_failure(key)
        return _resp(401, "Invalid username or password", wait)

    throttle.reset(key)
    return result


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest):
    try:
        return await tokens.rotate(body.refresh_token)
    except TokenError:
        raise HTTPException(401, "Invalid refresh token")


@router.post("/logout", status_code=204)
async def logout(body: RefreshRequest):
    await tokens.logout(body.refresh_token)


@router.get("/me", response_model=AccountPublic)
async def me(acc: Account = Depends(get_current_user)):
    return acc
