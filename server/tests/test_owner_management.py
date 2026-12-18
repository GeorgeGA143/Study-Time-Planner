from tests.conftest import bearer, login, make_user


async def test_owner_updates_schedule_metadata(client, owner_h):
    created = await client.post(
        "/schedules",
        headers=owner_h,
        params={
            "name": "Autumn", "tz": "Europe/Moscow",
            "semester_start": "2026-09-01",
        },
    )
    assert created.status_code == 201
    schedule_id = created.json()["schedule_id"]

    updated = await client.patch(
        f"/schedules/{schedule_id}",
        headers=owner_h,
        params={
            "name": "Autumn 2", "tz": "Asia/Bishkek",
            "semester_start": "2026-09-07",
        },
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "schedule_id": schedule_id,
        "name": "Autumn 2",
        "version": 1,
        "group_ids": {},
        "timezone": "Asia/Bishkek",
        "semester_start": "2026-09-07",
    }


async def test_username_rename_request_lifecycle(client, owner_h):
    user_h = await make_user(client, owner_h, "student")
    accounts = (await client.get("/accounts", headers=owner_h)).json()
    user_id = next(account["id"] for account in accounts if account["username"] == "student")

    assert (await client.get("/accounts/rename", headers=user_h)).json() == {"allow": True}
    requested = await client.post(
        "/accounts/rename", headers=user_h, json={"username": "student-new"}
    )
    assert requested.status_code == 202
    assert requested.json() == {"username": "student-new"}
    assert (await client.get("/accounts/rename", headers=user_h)).json() == {"allow": False}
    assert (await client.get("/accounts/rename/all", headers=owner_h)).json() == [
        {"user_id": user_id, "username": "student-new"}
    ]

    accepted = await client.post(f"/accounts/rename/{user_id}", headers=owner_h)
    assert accepted.status_code == 200
    assert accepted.json()["username"] == "student-new"
    assert (await login(client, "student-new", "password-123"))["access_token"]


async def test_deleting_account_removes_its_rename_request(client, owner_h):
    user_h = await make_user(client, owner_h, "student")
    accounts = (await client.get("/accounts", headers=owner_h)).json()
    user_id = next(account["id"] for account in accounts if account["username"] == "student")
    assert (await client.post(
        "/accounts/rename", headers=user_h, json={"username": "student-new"}
    )).status_code == 202

    assert (await client.delete(f"/accounts/{user_id}", headers=owner_h)).status_code == 204
    assert (await client.get("/accounts/rename/all", headers=owner_h)).json() == []


async def test_account_update_cannot_break_account_records(client, owner_h):
    created = await client.post("/accounts", headers=owner_h, json={
        "username": "  Ёлка  ", "password": "password-123",
    })
    assert created.status_code == 201
    assert created.json()["username"] == "Ёлка"
    url = "/accounts/" + created.json()["id"]
    for field in ("username", "role", "is_active"):
        response = await client.patch(url, headers=owner_h, json={field: None})
        assert response.status_code == 422
    response = await client.patch(url, headers=owner_h, json={"role": "owner"})
    assert response.status_code == 403
    assert (await client.get("/accounts", headers=owner_h)).status_code == 200
    assert (await login(client, "ёлка", "password-123"))["access_token"]
