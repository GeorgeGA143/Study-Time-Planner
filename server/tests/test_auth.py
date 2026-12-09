from tests.conftest import bearer, login


async def test_wrong_password(client):
    r = await client.post("/auth/login", json={"username": "owner", "password": "bad"})
    assert r.status_code == 401


async def test_me_requires_token(client):
    assert (await client.get("/auth/me")).status_code in (401, 403)


async def test_refresh_rotation_and_logout(client):
    t = await login(client, "owner", "owner-password-1")
    r = await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    # старый refresh уже использован
    r = await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 401
    # logout отзывает новый
    await client.post("/auth/logout", json={"refresh_token": new["refresh_token"]})
    r = await client.post("/auth/refresh", json={"refresh_token": new["refresh_token"]})
    assert r.status_code == 401


async def test_access_token_not_accepted_as_refresh(client):
    t = await login(client, "owner", "owner-password-1")
    r = await client.post("/auth/refresh", json={"refresh_token": t["access_token"]})
    assert r.status_code == 401
