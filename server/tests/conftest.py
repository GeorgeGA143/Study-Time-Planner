import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="sched_test_")
os.environ.update(DATA_DIR=_TMP, JWT_SECRET="test-secret-" + "x" * 40,
                  OWNER_LOGIN="owner", OWNER_PASSWORD="owner-password-1")

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.constants import ACCOUNTS_DIR, ATTENDANCE_DIR, SCHEDULES_DIR
from app.main import app
from app.services import accounts, storage
from app.services import throttle

DAYS = ["monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday"]


@pytest.fixture(autouse=True)
async def clean_db():
    storage._locks.clear()
    throttle._state.clear()
    for d in (ACCOUNTS_DIR, SCHEDULES_DIR, ATTENDANCE_DIR):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    await accounts.ensure_owner()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app),
                           base_url="http://test") as c:
        yield c


async def login(c, username, password):
    r = await c.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def owner_h(client):
    return bearer(await login(client, "owner", "owner-password-1"))


async def make_user(c, owner_h, username, role="user", **extra):
    r = await c.post("/accounts", headers=owner_h, json={
        "username": username, "password": "password-123", "role": role, **extra})
    assert r.status_code == 201, r.text
    return bearer(await login(c, username, "password-123"))


@pytest.fixture
def group_payload():
    # занятия на каждый день, весь день: отметка не зависит от времени запуска
    lesson = {"id": "l1", "subject": "Math", "from_time": "00:00", "to_time": "23:59"}
    return {"id": "g1", "name": "A", "days": {d: [lesson] for d in DAYS}}

