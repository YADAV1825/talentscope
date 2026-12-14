import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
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


def test_advisory_lease_timeout_and_failed_initialization():
    from app.persistence import Repository

    class FakeDB:
        closed = False
        acquired = False

        def execute(self, sql):
            if "pg_try_advisory_lock" in sql:
                return self
            return []

        def fetchone(self):
            return {"acquired": self.acquired}

    blocked = Repository(FakeDB())
    blocked.start(lambda: pytest.fail("initialized without ownership"), timeout=0)
    with pytest.raises(RuntimeError, match="lease unavailable"):
        blocked.require_lease(timeout=1)
    assert blocked.lease_failed and not blocked.lease_acquired
    blocked.stop()

    broken = Repository(FakeDB())
    broken.db.acquired = True

    def fail():
        raise ValueError("migration failed")

    with pytest.raises(ValueError, match="migration"):
        broken.start(fail)
    with pytest.raises(RuntimeError, match="lease unavailable"):
        broken.require_lease(timeout=0)


def test_writer_lease_recovers_after_transient_disconnect(monkeypatch):
    from datetime import UTC, datetime

    import psycopg

    from app.api import Record
    from app.persistence import Repository

    monkeypatch.setattr("app.persistence.time.sleep", lambda *_: None)

    class TransientDB:
        def __init__(self, *, fail_once=False, acquired=True):
            self.closed = False
            self.fail_once = fail_once
            self.acquired = acquired
            self.writes = 0

        def close(self):
            self.closed = True

        def execute(self, sql, params=None):
            if "pg_try_advisory_lock" in sql:
                return self
            if self.fail_once and "INSERT INTO talent.runs" in sql:
                self.fail_once = False
                self.closed = True
                raise psycopg.errors.AdminShutdown("terminating connection")
            if "INSERT INTO talent.runs" in sql:
                self.writes += 1
            return []

        def fetchone(self):
            return {"acquired": self.acquired}

    first = TransientDB(fail_once=True)
    second = TransientDB(acquired=True)
    repo = Repository(first, connect=lambda: second)
    repo.start(lambda: None, timeout=0)
    rec = Record(
        id=uuid4(),
        owner="guest:test",
        request_id=uuid4(),
        fingerprint="abc",
        request="Data Analyst, Bangalore",
        created=datetime.now(UTC),
    )
    repo.save(rec)
    assert repo.db is second and second.writes == 1 and not repo.lease_failed

    third = TransientDB(acquired=False)
    repo._connect = lambda: third
    second.close()
    with pytest.raises(RuntimeError, match="lease unavailable"):
        repo.require_lease(timeout=0)
    assert third.closed and repo.lease_failed and not repo.lease_acquired
    repo.stop()


@pytest.mark.skipif(not DB, reason="Requires migrated disposable TEST_DATABASE_URL")
def test_postgres_rolling_handoff_and_preference():
    # Two real PostgreSQL sessions, with the successor staying up after the
    # predecessor exits. An empty pre-handoff history would lose the paused run.
    with ExitStack() as stack:
        with client(DB, starts_per_minute=100) as outgoing:
            body = dict(request="Engineer, Texas", request_id=str(uuid4()), currency="GBP")
            path = "/api/runs/" + outgoing.post("/api/runs", json=body).json()["id"]
            pause = wait(outgoing, path)["pause"]
            incoming = stack.enter_context(client(DB, guest_daily=100, starts_per_minute=100))
            assert incoming.get("/api/ready").status_code == 200
            assert not incoming.app.state.runner.repo.lease_acquired
        assert incoming.get(path).json()["pause"] == pause
        complete(
            incoming,
            path,
            {"pause_id": pause["pause_id"], "answers": ["Software Engineering", "Austin"]},
        )
        next_run = incoming.post(
            "/api/runs", json=dict(request="Data Analyst, Bangalore", request_id=str(uuid4()))
        ).json()
        next_path = "/api/runs/" + next_run["id"]
        assert wait(incoming, next_path)["status"] == "completed"
        assert incoming.get(next_path + "/brief").json()["compensation"]["currency"] == "GBP"
        # Verify transient session disconnect heals automatically while still failing closed if reconnect fails.
        incoming.app.state.runner.repo.db.close()
        assert incoming.get("/api/history").status_code == 200
        assert incoming.get("/api/ready").status_code == 200
        incoming.app.state.runner.repo._connect = None
        incoming.app.state.runner.repo.db.close()
        response = incoming.get("/api/history", headers={"Origin": "http://localhost:5173"})
        assert response.status_code == 503
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert incoming.get("/api/ready").status_code == 503


@pytest.mark.skipif(not DB, reason="Requires migrated disposable TEST_DATABASE_URL")
def test_crash_after_resume_admission(monkeypatch):
    with client(DB, guest_daily=100, starts_per_minute=100) as c:
        path, payload = start(c)
        # Lose the queued command after the 202, before the next checkpoint.
        monkeypatch.setattr(c.app.state.runner, "execute", lambda *_: None)
        assert c.post(path + "/resume", json=payload).status_code == 202
    with client(DB) as c:
        assert c.get(path).json()["status"] == "failed"
        assert c.post(path + "/resume", json=payload).status_code == 409
