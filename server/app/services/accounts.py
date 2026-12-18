import asyncio
from uuid import uuid4

from app.core.config import settings
from app.core.constants import ACCOUNTS_DIR, Role
from app.core.security import hash_password, verify_password
from app.models.account import Account, AccountCreate, AccountPublic, AccountUpdate
from app.models.auth import TokenPair
from app.services.errors import ConflictError, ForbiddenError, NotFoundError
from app.services.storage import read_json, update_json
from app.services.tokens import issue_pair

FILE = ACCOUNTS_DIR / "accounts.json"
RENAME_REQUESTS_FILE = ACCOUNTS_DIR / "rename_requests.json"


async def _all() -> dict[str, dict]:
    return await read_json(FILE, {})


async def get_by_id(user_id: str) -> Account | None:
    raw = (await _all()).get(user_id)
    return Account(**raw) if raw else None


async def get_by_username(username: str) -> Account | None:
    for raw in (await _all()).values():
        if raw["username"].lower() == username.lower():
            return Account(**raw)
    return None


async def list_accounts() -> list[AccountPublic]:
    return [AccountPublic(**r) for r in (await _all()).values()]


async def _create(data: AccountCreate) -> Account:
    pw_hash = await asyncio.to_thread(hash_password, data.password)

    def op(db: dict) -> Account:
        if (any(a["username"].lower() == data.username.lower() for a in db.values())):
            raise ConflictError("Username taken")
        acc = Account(id=uuid4().hex, username=data.username, password_hash=pw_hash,
                      role=data.role, schedule_id=data.schedule_id,
                      group_id=data.group_id)
        db[acc.id] = acc.model_dump(mode="json")
        return acc

    return await update_json(FILE, op, {})


async def create_account(data: AccountCreate, actor_role: Role) -> Account:
    if data.role == Role.OWNER:
        raise ForbiddenError("Owner cannot be created")
    if actor_role != Role.OWNER:
        raise ForbiddenError("Only owner can create accounts")
    return await _create(data)


async def update_account(user_id: str, upd: AccountUpdate) -> Account:
    pw_hash = await asyncio.to_thread(hash_password, upd.password) if upd.password else None

    def op(db: dict) -> Account:
        if user_id not in db:
            raise NotFoundError("Account not found")
        acc = Account(**db[user_id])
        if upd.role == Role.OWNER:
            raise ForbiddenError("Cannot assign owner role")
        if acc.role == Role.OWNER and (
            upd.is_active is False or upd.role is not None
        ):
            raise ForbiddenError("Unallowed to change role or activity for owner")
        if upd.username is not None and any(
            other_id != user_id
            and raw["username"].lower() == upd.username.lower()
            for other_id, raw in db.items()
        ):
            raise ConflictError("Username taken")
        for k, v in upd.model_dump(exclude_unset=True, exclude={"password"}).items():
            setattr(acc, k, v)
        if pw_hash:
            acc.password_hash = pw_hash
        db[user_id] = acc.model_dump(mode="json")
        return acc

    return await update_json(FILE, op, {})


async def delete_account(user_id: str) -> None:
    def op(db: dict) -> None:
        if user_id not in db:
            raise NotFoundError("Account not found")
        if db[user_id]["role"] == Role.OWNER.value:
            raise ForbiddenError("Owner cannot be deleted")
        del db[user_id]

    await update_json(FILE, op, {})

    def drop_request(requests: dict) -> None:
        requests.pop(user_id, None)

    await update_json(RENAME_REQUESTS_FILE, drop_request, {})


async def get_rename_request(user_id: str) -> dict | None:
    request = (await read_json(RENAME_REQUESTS_FILE, {})).get(user_id)
    return dict(request) if isinstance(request, dict) else None


async def can_request_rename(user_id: str) -> bool:
    return await get_rename_request(user_id) is None


async def request_rename(user_id: str, username: str) -> dict:
    """Store one pending username request per user in a separate JSON DB."""
    requested = username.strip()

    def op(requests: dict) -> dict:
        if user_id in requests:
            raise ConflictError("Username change already requested")
        if any(
            isinstance(request, dict)
            and request.get("username", "").lower() == requested.lower()
            for request in requests.values()
        ):
            raise ConflictError("Username change already requested")
        requests[user_id] = {"username": requested}
        return dict(requests[user_id])

    # Check both existence and username uniqueness before persisting a request.
    account = await get_by_id(user_id)
    if account is None:
        raise NotFoundError("Account not found")
    if account.username.lower() == requested.lower():
        raise ConflictError("New username matches the current one")
    if await get_by_username(requested):
        raise ConflictError("Username taken")
    return await update_json(RENAME_REQUESTS_FILE, op, {})


async def list_rename_requests() -> list[dict[str, str]]:
    requests = await read_json(RENAME_REQUESTS_FILE, {})
    return [
        {"user_id": user_id, "username": request["username"]}
        for user_id, request in requests.items()
        if isinstance(request, dict) and isinstance(request.get("username"), str)
    ]


async def accept_rename_request(user_id: str) -> Account:
    request = await get_rename_request(user_id)
    if request is None:
        raise NotFoundError("Rename request not found")
    account = await update_account(
        user_id, AccountUpdate(username=request["username"])
    )

    def op(requests: dict) -> None:
        requests.pop(user_id, None)

    await update_json(RENAME_REQUESTS_FILE, op, {})
    return account


async def authenticate(username: str, password: str) -> TokenPair | None:
    acc = await get_by_username(username)
    if not acc or not acc.is_active:
        return None
    ok = await asyncio.to_thread(verify_password, password, acc.password_hash)
    return await issue_pair(acc) if ok else None


async def ensure_owner() -> None:
    """Вызывать на старте приложения (lifespan)."""
    if any(a.role == Role.OWNER for a in await list_accounts()):
        return
    if not (settings.owner_login and settings.owner_password):
        raise RuntimeError("Set OWNER_LOGIN and OWNER_PASSWORD in .env")
    await _create(AccountCreate(username=settings.owner_login,
                                password=settings.owner_password, role=Role.OWNER))

