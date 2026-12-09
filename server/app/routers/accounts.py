from app.core.constants import Role
from app.core.deps import get_current_user, require_role
from app.models.account import (
    Account,
    AccountCreate,
    AccountPublic,
    AccountUpdate,
    RenameRequest,
)
from app.services import accounts, tokens
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/accounts", tags=["accounts"])
_owner = require_role(Role.OWNER)


@router.get("", response_model=list[AccountPublic])
async def list_all(_: AccountPublic = Depends(_owner)):
    return await accounts.list_accounts()


@router.post("", response_model=AccountPublic, status_code=201)
async def create(body: AccountCreate, me: Account = Depends(_owner)):
    return await accounts.create_account(body, me.role)


@router.patch("/{user_id}", response_model=AccountPublic)
async def update(user_id: str, body: AccountUpdate, _: Account = Depends(_owner)):
    acc = await accounts.update_account(user_id, body)
    if body.password or body.is_active is False:
        await tokens.revoke_all(user_id)
    return acc


@router.delete("/{user_id}", status_code=204)
async def delete(user_id: str, _: Account = Depends(_owner)):
    await accounts.delete_account(user_id)
    await tokens.revoke_all(user_id)


@router.get("/rename")
async def get_rename_allow(me: Account = Depends(get_current_user)):
    return {"allow": await accounts.can_request_rename(me.id)}


@router.post("/rename", status_code=202)
async def send_new_name(
    body: RenameRequest, me: Account = Depends(get_current_user)
):
    request = await accounts.request_rename(me.id, body.username)
    return {"username": request["username"]}


@router.get("/rename/all")
async def get_all_requests(_: Account = Depends(_owner)):
    return await accounts.list_rename_requests()


@router.post("/rename/{user_id}")
async def accept_rename(user_id: str, _: Account = Depends(_owner)):
    account = await accounts.accept_rename_request(user_id)
    await tokens.revoke_all(user_id)
    return AccountPublic(**account.model_dump())
