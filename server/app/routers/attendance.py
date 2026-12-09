from datetime import date

from fastapi import APIRouter, Depends

from app.core.constants import Role
from app.core.deps import get_current_user, require_role
from app.models.account import Account
from app.models.attendance import AttendanceRecord, MarkRequest
from app.services import attendance
from app.services.errors import ForbiddenError

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.post("/mark", response_model=AttendanceRecord)
async def mark(body: MarkRequest, me: Account = Depends(get_current_user)):
    if me.role != Role.USER:
        raise ForbiddenError("Only user can attend on lesson")
    return await attendance.mark(me, body.lesson_id)


@router.get("/me", response_model=list[str])
async def my_marks(day: date, me: Account = Depends(get_current_user)):
    return await attendance.get_marked_ids(me, day)


@router.get("/{schedule_id}", response_model=list[AttendanceRecord])
async def day_records(schedule_id: str, day: date,
                      _: Account = Depends(require_role(Role.OWNER))):
    return await attendance.get_day_records(schedule_id, day)
