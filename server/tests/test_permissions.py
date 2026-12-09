from tests.conftest import make_user


async def test_only_owner_manages_accounts(client, owner_h):
    admin_h = await make_user(client, owner_h, "admin1", "admin")
    r = await client.post("/accounts", headers=admin_h, json={
        "username": "hacker", "password": "password-123"})
    assert r.status_code == 403


async def test_owner_cannot_be_created_or_deleted(client, owner_h):
    r = await client.post("/accounts", headers=owner_h, json={
        "username": "owner2", "password": "password-123", "role": "owner"})
    assert r.status_code == 403
    me = (await client.get("/auth/me", headers=owner_h)).json()
    assert (await client.delete(f"/accounts/{me['id']}", headers=owner_h)).status_code == 403


async def test_admin_cannot_create_or_delete_schedule(client, owner_h):
    admin_h = await make_user(client, owner_h, "admin1", "admin")
    assert (await client.post("/schedules?name=X", headers=admin_h)).status_code == 403
    sid = (await client.post("/schedules?name=X", headers=owner_h)).json()["schedule_id"]
    assert (await client.delete(f"/schedules/{sid}", headers=admin_h)).status_code == 403


async def test_admin_can_edit_and_view_schedule(client, owner_h, group_payload):
    admin_h = await make_user(client, owner_h, "admin1", "admin")
    sid = (await client.post("/schedules?name=X", headers=owner_h)).json()["schedule_id"]
    r = await client.put(f"/schedules/{sid}/groups/g1", headers=admin_h, json=group_payload)
    assert r.status_code == 200
    assert (await client.get(f"/schedules/{sid}", headers=admin_h)).json()["version"] == 1


async def test_user_sees_only_own_schedule(client, owner_h):
    s1 = (await client.post("/schedules?name=A", headers=owner_h)).json()["schedule_id"]
    s2 = (await client.post("/schedules?name=B", headers=owner_h)).json()["schedule_id"]
    user_h = await make_user(client, owner_h, "user1", schedule_id=s1, group_id="g1")
    assert (await client.get(f"/schedules/{s1}", headers=user_h)).status_code == 200
    assert (await client.get(f"/schedules/{s2}", headers=user_h)).status_code == 403


async def test_admin_cannot_see_attendance(client, owner_h):
    admin_h = await make_user(client, owner_h, "admin1", "admin")
    r = await client.get("/attendance/x?day=2026-01-01", headers=admin_h)
    assert r.status_code == 403