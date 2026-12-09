from datetime import datetime
from zoneinfo import ZoneInfo

import time_machine

BAD = {"username": "owner", "password": "wrong-password"}
GOOD = {"username": "owner", "password": "owner-password-1"}


async def test_lockout_flow(client):
    with time_machine.travel(
        datetime(2026, 9, 7, 12, tzinfo=ZoneInfo("UTC")), tick=False
    ) as t:
        # первые две ошибки без задержки, на третьей 30 секунд
        for expected in (0, 0, 30):
            r = await client.post("/auth/login", json=BAD)
            assert r.status_code == 401
            assert r.json()["retry_after"] == expected

        # верный пароль, но таймер ещё не истёк
        r = await client.post("/auth/login", json=GOOD)
        assert r.status_code == 429
        assert r.headers["retry-after"] == "30"

        # таймер истёк, вход проходит
        t.shift(31)
        r = await client.post("/auth/login", json=GOOD)
        assert r.status_code == 200

        # после успешного входа счётчик сброшен
        r = await client.post("/auth/login", json=BAD)
        assert r.status_code == 401
        assert r.json()["retry_after"] == 0
