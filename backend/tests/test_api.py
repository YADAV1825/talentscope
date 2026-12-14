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
    # Remote PostgreSQL checkpointer setup and resume queries take longer than local memory runs.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        data = c.get(path).json()
        if data.get("status") != "running":
            return data
        time.sleep(0.1)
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


def test_both_auth_and_jwks_outage(monkeypatch):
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
    token = jwt.encode(
        dict(
            sub="one",
            sid="session",
            iss=issuer,
            azp="http://localhost:5173",
            iat=now,
            exp=now + 60,
            nbf=now,
        ),
        key,
        algorithm="RS256",
    )
    with client(auth_mode="both", clerk_issuer=issuer) as c:
        # Guest works
        assert c.get("/api/history").status_code == 200
        # Mixed credentials rejected
        assert (
            c.get("/api/history", headers={"Authorization": "Bearer " + token}).status_code == 401
        )
        # Pure Bearer works
        del c.headers["X-Guest-Token"]
        assert (
            c.get("/api/history", headers={"Authorization": "Bearer " + token}).status_code == 200
        )
        # JWKS connection failure maps to 503 rather than 401
        monkeypatch.setattr(
            jwt.PyJWKClient,
            "get_signing_key_from_jwt",
            lambda *_: (_ for _ in ()).throw(jwt.PyJWKClientConnectionError("network down")),
        )
        assert (
            c.get("/api/history", headers={"Authorization": "Bearer " + token}).status_code == 503
        )


def test_clarification_stage_not_duplicated():
    with client() as c:
        path, payload = start(c)
        complete(c, path, payload)
        stages = [e["stage"] for e in c.get(path + "/events").json()]
        assert stages.count("Reviewed hiring scope") == 1


def test_advisory_lease_handoff_and_split_brain_guard(monkeypatch):
    from app.persistence import Repository

    monkeypatch.setattr("app.persistence.time.sleep", lambda *_: None)
    clock = [0.0]

    def fake_mono():
        clock[0] += 0.3
        return clock[0]

    monkeypatch.setattr("app.persistence.time.monotonic", fake_mono)

    class FakeResult:
        def __init__(self, row=None, rows=None):
            self._row = row
            self._rows = rows or []

        def fetchone(self):
            return self._row

        def __iter__(self):
            return iter(self._rows)

    class FakeDB:
        def __init__(self, responses):
            self.responses = list(responses)

        def execute(self, sql, params=None):
            if "pg_try_advisory_lock" in sql:
                ok = self.responses.pop(0) if self.responses else False
                return FakeResult(row={"acquired": ok})
            if "SELECT snapshot" in sql:
                return FakeResult(rows=[])
            return FakeResult()

    handoff = Repository(FakeDB([False, False, True]))
    assert not handoff.lease_acquired
    handoff.require_lease(timeout=5)
    assert handoff.lease_acquired and not handoff.lease_failed

    blocked = Repository(FakeDB([False]))
    with pytest.raises(RuntimeError, match="one TalentScope process"):
        blocked.require_lease(timeout=1)
    assert blocked.lease_failed and not blocked.lease_acquired
