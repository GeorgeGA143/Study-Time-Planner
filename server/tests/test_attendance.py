from tests.conftest import make_user


async def _setup(client, owner_h, group_payload):
    sid = (await client.post("/schedules?name=X", headers=owner_h)).json()["schedule_id"]
    await client.put(f"/schedules/{sid}/groups/g1", headers=owner_h, json=group_payload)
    return sid, await make_user(client, owner_h, "user1", schedule_id=sid, group_id="g1")


async def test_mark_and_duplicate(client, owner_h, group_payload):
    _, user_h = await _setup(client, owner_h, group_payload)
    r = await client.post("/attendance/mark", headers=user_h, json={"lesson_id": "l1"})
    assert r.status_code == 200
    r = await client.post("/attendance/mark", headers=user_h, json={"lesson_id": "l1"})
    assert r.status_code == 409


async def test_mark_unknown_lesson(client, owner_h, group_payload):
    _, user_h = await _setup(client, owner_h, group_payload)
    r = await client.post("/attendance/mark", headers=user_h, json={"lesson_id": "nope"})
    assert r.status_code == 404


async def test_mark_without_binding(client, owner_h):
    user_h = await make_user(client, owner_h, "user2")
    r = await client.post("/attendance/mark", headers=user_h, json={"lesson_id": "l1"})
    assert r.status_code == 403