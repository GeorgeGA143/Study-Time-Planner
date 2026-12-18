from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.conftest import DAYS, bearer, login, make_user

UTC = ZoneInfo("UTC")
# 2026-09-07 понедельник, старт семестра: неделя 0 = нечётная


def at(*args):
    return time_machine.travel(datetime(*args, tzinfo=UTC), tick=False)


async def world(c, tz="Europe/Moscow", parity="all", frm="10:00", to="11:30"):
    """Всё создаём внутри travel, чтобы JWT и даты были согласованы."""
    owner_h = bearer(await login(c, "owner", "owner-password-1"))
    r = await c.post("/schedules", headers=owner_h, params={
        "name": "X", "tz": tz, "semester_start": "2026-09-07"})
    sid = r.json()["schedule_id"]
    lesson = {"id": "l1", "subject": "Math", "from_time": frm,
              "to_time": to, "week_parity": parity}
    group = {"id": "g1", "name": "A", "has_week_parity": True,
             "days": {d: [lesson] for d in DAYS}}
    await c.put(f"/schedules/{sid}/groups/g1", headers=owner_h, json=group)
    user_h = await make_user(c, owner_h, "user1", schedule_id=sid, group_id="g1")
    return owner_h, user_h, sid


async def mark(c, h):
    r = await c.post("/attendance/mark", headers=h, json={"lesson_id": "l1"})
    return r.status_code


# Москва = UTC+3, пара 10:00-11:30 МСК = 07:00-08:30 UTC
@pytest.mark.parametrize("hh, mm, expected", [
    (6, 59, 403), (7, 0, 200), (8, 30, 200), (8, 31, 403),
])
async def test_lesson_time_boundaries(client, hh, mm, expected):
    with at(2026, 9, 7, hh, mm):
        _, user_h, _ = await world(client)
        assert await mark(client, user_h) == expected


@pytest.mark.parametrize("day, expected", [(7, 200), (14, 404)])
async def test_week_parity(client, day, expected):
    # пара только по нечётным: неделя 0 (7 сен) ок, неделя 1 (14 сен) нет
    with at(2026, 9, day, 7, 30):
        _, user_h, _ = await world(client, parity="odd")
        assert await mark(client, user_h) == expected


async def test_timezone_changes_result_for_same_instant(client):
    # 00:30 UTC = 10:30 во Владивостоке (UTC+10) и 03:30 в Москве
    with at(2026, 9, 7, 0, 30):
        _, vl_h, _ = await world(client, tz="Asia/Vladivostok")
        assert await mark(client, vl_h) == 200


async def test_timezone_moscow_same_instant_rejected(client):
    with at(2026, 9, 7, 0, 30):
        _, msk_h, _ = await world(client, tz="Europe/Moscow")
        assert await mark(client, msk_h) == 403


async def test_record_date_uses_schedule_timezone(client):
    # 06 сен 15:30 UTC = 07 сен 01:30 во Владивостоке
    with at(2026, 9, 6, 15, 30):
        owner_h, user_h, sid = await world(
            client, tz="Asia/Vladivostok", frm="00:00", to="23:59")
        assert await mark(client, user_h) == 200
        for day, count in (("2026-09-07", 1), ("2026-09-06", 0)):
            r = await client.get(f"/attendance/{sid}", headers=owner_h,
                                 params={"day": day})
            assert len(r.json()) == count


@pytest.mark.parametrize("tz", ["Mars/Base", "../etc/passwd", ""])
async def test_invalid_timezone_rejected(client, owner_h, tz):
    r = await client.post("/schedules", headers=owner_h,
                          params={"name": "X", "tz": tz})
    assert r.status_code == 400


async def test_week_changes_on_monday_even_when_semester_starts_on_tuesday(client):
    with at(2026, 9, 7, 7, 30):
        owner_h, user_h, sid = await world(client, parity="even")
        response = await client.patch(
            f"/schedules/{sid}", params={"semester_start": "2026-09-01"}, headers=owner_h
        )
        assert response.status_code == 200
        assert await mark(client, user_h) == 200


async def test_cannot_mark_before_semester(client):
    with at(2026, 9, 6, 7, 30):
        _, user_h, _ = await world(client)
        assert await mark(client, user_h) == 403
