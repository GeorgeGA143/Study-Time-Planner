import asyncio

from tests.conftest import make_user


async def test_concurrent_edits_different_groups_preserve_both(client, owner_h):
    admin_a = await make_user(client, owner_h, "admin_a", "admin")
    admin_b = await make_user(client, owner_h, "admin_b", "admin")
    sid = (await client.post("/schedules?name=Fall", headers=owner_h)).json()["schedule_id"]

    g1 = {
        "id": "g1",
        "name": "ИВТ-1",
        "days": {
            "monday": [
                {"id": "l1", "subject": "Math", "from_time": "09:00", "to_time": "10:30"}
            ]
        },
    }
    g2 = {
        "id": "g2",
        "name": "ИВТ-2",
        "days": {
            "tuesday": [
                {"id": "l2", "subject": "Physics", "from_time": "11:00", "to_time": "12:30"}
            ]
        },
    }

    r1, r2 = await asyncio.gather(
        client.put(
            f"/schedules/{sid}/groups/g1",
            headers={**admin_a, "X-Expected-Version": "0"},
            json=g1,
        ),
        client.put(
            f"/schedules/{sid}/groups/g2",
            headers={**admin_b, "X-Expected-Version": "0"},
            json=g2,
        ),
    )
    assert r1.status_code == 200
    assert r2.status_code == 200

    sched = (await client.get(f"/schedules/{sid}", headers=admin_a)).json()
    assert sched["version"] == 2
    assert {g["id"] for g in sched["groups"]} == {"g1", "g2"}


async def test_concurrent_edit_same_group_detects_conflict_and_stamps_lesson_versions(
    client, owner_h
):
    admin_a = await make_user(client, owner_h, "admin_a", "admin")
    admin_b = await make_user(client, owner_h, "admin_b", "admin")
    sid = (await client.post("/schedules?name=Fall", headers=owner_h)).json()["schedule_id"]

    initial = {
        "id": "g1",
        "name": "ИВТ-1",
        "days": {
            "monday": [
                {"id": "l1", "subject": "Math", "from_time": "09:00", "to_time": "10:30"},
                {"id": "l2", "subject": "Physics", "from_time": "11:00", "to_time": "12:30"},
            ]
        },
    }
    r0 = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "0"},
        json=initial,
    )
    assert r0.status_code == 200
    assert r0.json()["version"] == 1

    # Admin A edits l1 only
    edit_a = {
        "id": "g1",
        "name": "ИВТ-1",
        "days": {
            "monday": [
                {"id": "l1", "subject": "Algebra", "from_time": "09:00", "to_time": "10:30"},
                {"id": "l2", "subject": "Physics", "from_time": "11:00", "to_time": "12:30"},
            ]
        },
    }
    ra = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "1"},
        json=edit_a,
    )
    assert ra.status_code == 200
    body_a = ra.json()
    assert body_a["version"] == 2
    versions_a = {l["id"]: l["version"] for l in body_a["days"]["monday"]}
    assert versions_a == {"l1": 2, "l2": 1}

    # Admin B (still at version 1) edits l2 only -> must get 409 with current_group
    edit_b = {
        "id": "g1",
        "name": "ИВТ-1",
        "days": {
            "monday": [
                {"id": "l1", "subject": "Math", "from_time": "09:00", "to_time": "10:30"},
                {"id": "l2", "subject": "Chemistry", "from_time": "11:00", "to_time": "12:30"},
            ]
        },
    }
    rb = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_b, "X-Expected-Version": "1"},
        json=edit_b,
    )
    assert rb.status_code == 409
    conflict = rb.json()
    assert conflict["current_version"] == 2
    assert conflict["deleted"] is False
    assert conflict["current_group"]["version"] == 2
    conflict_l_versions = {
        l["id"]: l["version"] for l in conflict["current_group"]["days"]["monday"]
    }
    assert conflict_l_versions == {"l1": 2, "l2": 1}

    # Verify Admin A's edit was NOT overwritten
    stored = (await client.get(f"/schedules/{sid}", headers=admin_a)).json()
    stored_subjects = {l["id"]: l["subject"] for l in stored["groups"][0]["days"]["monday"]}
    assert stored_subjects == {"l1": "Algebra", "l2": "Physics"}


async def test_delete_vs_edit_conflicts_are_rejected(client, owner_h):
    admin_a = await make_user(client, owner_h, "admin_a", "admin")
    admin_b = await make_user(client, owner_h, "admin_b", "admin")
    sid = (await client.post("/schedules?name=Fall", headers=owner_h)).json()["schedule_id"]

    g1 = {
        "id": "g1",
        "name": "ИВТ-1",
        "days": {
            "monday": [
                {"id": "l1", "subject": "Math", "from_time": "09:00", "to_time": "10:30"}
            ]
        },
    }
    r0 = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "0"},
        json=g1,
    )
    assert r0.status_code == 200

    # Admin A updates g1 to version 2
    g1_v2 = {**g1, "name": "ИВТ-1-обновл"}
    r1 = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "1"},
        json=g1_v2,
    )
    assert r1.status_code == 200

    # Admin B tries to delete stale version 1 -> 409 Conflict
    rd = await client.delete(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_b, "X-Expected-Version": "1"},
    )
    assert rd.status_code == 409
    assert rd.json()["current_version"] == 2

    # Admin A deletes current version 2 -> 204
    rd_ok = await client.delete(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "2"},
    )
    assert rd_ok.status_code == 204

    # Admin B tries to save stale edit (expected_version=2) to deleted group -> 409 deleted=True
    r_resurrect = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_b, "X-Expected-Version": "2"},
        json=g1,
    )
    assert r_resurrect.status_code == 409
    assert r_resurrect.json()["deleted"] is True


async def test_duplicate_group_name_rejected_and_version_conflict_takes_precedence(
    client, owner_h
):
    admin_a = await make_user(client, owner_h, "admin_a", "admin")
    admin_b = await make_user(client, owner_h, "admin_b", "admin")
    sid = (await client.post("/schedules?name=Fall", headers=owner_h)).json()["schedule_id"]

    g1 = {"id": "g1", "name": "ИВТ-1", "days": {}}
    r1 = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "0"},
        json=g1,
    )
    assert r1.status_code == 200

    # Admin B tries to create another group with the same name (case/whitespace insensitive)
    g2_dup = {"id": "g2", "name": "  ивт-1 ", "days": {}}
    r_dup = await client.put(
        f"/schedules/{sid}/groups/g2",
        headers={**admin_b, "X-Expected-Version": "0"},
        json=g2_dup,
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["duplicate_name"] is True
    assert r_dup.json()["existing_group_id"] == "g1"

    # Admin A renames g1 -> "ИВТ-2", then creates g2 -> "ИВТ-1"
    r1_rename = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_a, "X-Expected-Version": "1"},
        json={"id": "g1", "name": "ИВТ-2", "days": {}},
    )
    assert r1_rename.status_code == 200
    r2_ok = await client.put(
        f"/schedules/{sid}/groups/g2",
        headers={**admin_a, "X-Expected-Version": "0"},
        json={"id": "g2", "name": "ИВТ-1", "days": {}},
    )
    assert r2_ok.status_code == 200

    # Admin B (stale on g1 v1 with old name "ИВТ-1") must receive a version conflict
    # with current_group (so 3-way merge can run), NOT a duplicate_name error.
    r_stale = await client.put(
        f"/schedules/{sid}/groups/g1",
        headers={**admin_b, "X-Expected-Version": "1"},
        json={"id": "g1", "name": "ИВТ-1", "days": {}},
    )
    assert r_stale.status_code == 409
    body = r_stale.json()
    assert body.get("duplicate_name") is None
    assert body["current_group"]["name"] == "ИВТ-2"
