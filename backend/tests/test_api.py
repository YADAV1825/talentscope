import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from tests.doubles import TestAnalyst, ad, search

TOKEN = uuid4().hex + uuid4().hex
headers = {"X-Guest-Token": TOKEN}
DB = os.getenv("TEST_DATABASE_URL")


def client(db=None, **opts):
    settings = Settings(
        _env_file=None, database_url=db, adzuna_app_id="test", adzuna_app_key="test", **opts
    )
    return TestClient(
        create_app(
            settings, analyst=TestAnalyst(), search=search(settings, [ad(i) for i in range(31)])
        ),
        headers=headers,
    )


def wait(c, path):
    for _ in range(250):
        data = c.get(path).json()
        if data.get("status") != "running":
            return data
        time.sleep(0.02)
    pytest.fail("Run did not settle")


def start(c):
    body = {"request": "Engineer, Texas", "request_id": str(uuid4())}
    res = c.post("/api/runs", json=body)
    assert res.status_code == 202, res.text
    assert c.post("/api/runs", json=body).json()["id"] == res.json()["id"]
    path = "/api/runs/" + res.json()["id"]
    data = wait(c, path)
    assert data["status"] == "awaiting_clarification", data
    return path, {
        "pause_id": data["pause"]["pause_id"],
        "answers": ["Software Engineering", "Austin"],
    }


def complete(c, path, payload):
    with ThreadPoolExecutor(2) as pool:
        responses = list(
            pool.map(lambda _: c.post(path + "/resume", json=payload).status_code, range(2))
        )
    assert sorted(responses) == [202, 409]
    status = wait(c, path)
    assert status["status"] == "completed", status
    b = c.get(path + "/brief").json()
    assert b["notes"]["exchanges"][0]["answer"] == "Software Engineering"
    assert b["evidence"] == c.get(path + "/evidence").json()
    assert b["role"] in c.get(path + "/brief/markdown").text
    assert status["events"] == c.get(path + "/events").json()


def test_isolation():
    with client() as c:
        path, payload = start(c)
        assert c.get(path + "/brief").status_code == 409
        assert c.post(path + "/resume", json=payload | {"answers": ["x"]}).status_code == 422
        complete(c, path, payload)
        c.headers["X-Guest-Token"] = "a" * 64
        assert not c.get("/api/history").json()
        for suffix in ["", "/brief", "/brief/markdown", "/events", "/evidence"]:
            assert c.get(path + suffix).status_code == 404
        assert c.post(path + "/resume", json=payload).status_code == 404
        assert c.get(path, headers={"Authorization": "Bearer invalid"}).status_code == 401


@pytest.mark.skipif(not DB, reason="Requires migrated disposable TEST_DATABASE_URL")
def test_restart():
    with client(DB) as c:
        path, payload = start(c)
    with client(DB) as c:
        complete(c, path, payload)
    with client(DB) as c:
        assert c.get(path + "/brief").json()["demand"]["relevant"] == 31


def test_auth(monkeypatch):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *_: jwt.PyJWK.from_dict(
            jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        ),
    )
    now = int(time.time())
    issuer = "https://issuer.example"
    claims = dict(
        sub="one",
        sid="session",
        iss=issuer,
        azp="http://localhost:5173",
        iat=now,
        exp=now + 60,
        nbf=now,
    )
    with client(auth_mode="clerk", clerk_issuer=issuer) as c:
        assert c.get("/api/history").status_code == 401
        del c.headers["X-Guest-Token"]
        for patch in [
            {"azp": "https://wrong.example"},
            {"exp": now - 10},
            {"iss": "other"},
            {"sts": "pending"},
            {},
        ]:
            token = jwt.encode(claims | patch, key, algorithm="RS256")
            c.headers["Authorization"] = "Bearer " + token
            assert c.get("/api/history").status_code == (401 if patch else 200)
        path, _ = start(c)
        c.headers["Authorization"] = "Bearer " + jwt.encode(
            claims | {"sub": "two"}, key, algorithm="RS256"
        )
        assert c.get(path).status_code == 404


def test_quota():
    with client(guest_daily=1) as c:
        start(c)
        assert (
            c.post("/api/runs", json={"request": "Another", "request_id": str(uuid4())}).status_code
            == 429
        )
