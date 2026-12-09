from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException

from app.core.constants import ROLE_LEVEL, Role
from app.core.deps import get_current_user, require_role
from app.models.account import Account
from app.models.schedule import Group, Schedule, ScheduleMeta
from app.services import schedules

router = APIRouter(prefix="/schedules", tags=["schedules"])
_admin = require_role(Role.ADMIN)
# app/routers/schedules.py
_owner = require_role(Role.OWNER)


@router.get("/my", response_model=Schedule)
async def my_schedule(me: Account = Depends(get_current_user)):
    if not me.schedule_id:
        raise HTTPException(404, "No schedule assigned")
    return await schedules.get_schedule(me.schedule_id)


@router.get("", response_model=list[ScheduleMeta])
async def list_all(_: Account = Depends(_admin)):
    return await schedules.list_metas()


@router.post("", response_model=ScheduleMeta, status_code=201)
async def create(name: str, tz: str = "Europe/Moscow",
                 semester_start: date | None = None,
                 _: Account = Depends(_owner)):
    return await schedules.create_schedule(name, tz, semester_start)


@router.patch("/{schedule_id}", response_model=ScheduleMeta)
async def update(
    schedule_id: str,
    name: str | None = None,
    tz: str | None = None,
    semester_start: date | None = None,
    _: Account = Depends(_owner),
):
    return await schedules.update_schedule(
        schedule_id, name=name, tz=tz, semester_start=semester_start
    )


@router.get("/{schedule_id}", response_model=Schedule)
async def get_one(schedule_id: str, me: Account = Depends(get_current_user)):
    if me.schedule_id != schedule_id and ROLE_LEVEL[me.role] < ROLE_LEVEL[Role.ADMIN]:
        raise HTTPException(403, "Forbidden")
    return await schedules.get_schedule(schedule_id)


@router.put("/{schedule_id}/groups/{group_id}", response_model=Group)
async def put_group(
    schedule_id: str,
    group_id: str,
    group: Group,
    expected_version: int | None = None,
    x_expected_version: int | None = Header(default=None, alias="X-Expected-Version"),
    _: Account = Depends(_admin),
):
    if group.id != group_id:
        raise HTTPException(422, "Group id mismatch")
    version = expected_version if expected_version is not None else x_expected_version
    return await schedules.save_group(
        schedule_id, group, expected_version=version
    )


@router.delete("/{schedule_id}/groups/{group_id}", status_code=204)
async def del_group(
    schedule_id: str,
    group_id: str,
    expected_version: int | None = None,
    x_expected_version: int | None = Header(default=None, alias="X-Expected-Version"),
    _: Account = Depends(_admin),
):
    version = expected_version if expected_version is not None else x_expected_version
    await schedules.delete_group(
        schedule_id, group_id, expected_version=version
    )


@router.delete("/{schedule_id}", status_code=204)
async def delete(schedule_id: str, _: Account = Depends(_owner)):
    await schedules.delete_schedule(schedule_id)
