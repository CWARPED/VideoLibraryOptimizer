"""Access control: PC is trusted, other devices must log in."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vlo.auth import hash_password, verify_password
from vlo.config import Settings
from vlo.deps import build_app_state
from vlo.main import create_app

PHONE = ("192.168.1.50", 50000)


@pytest.fixture
def app_state(tmp_path: Path):
    settings = Settings(db_path=tmp_path / "a.db", work_dir=tmp_path / "w")  # trusted = loopback
    state = build_app_state(settings)
    yield create_app(state), state
    state.db.close()


def test_hash_roundtrip():
    h = hash_password("correct horse")
    assert verify_password("correct horse", h)
    assert not verify_password("wrong", h)
    assert not verify_password("x", "garbage")


def test_pc_needs_no_password(app_state):
    app, _ = app_state
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        assert c.get("/api/jobs").status_code == 200
        assert c.get("/api/auth/status").json()["trusted"] is True


def test_phone_blocked_until_password_chosen_then_logged_in(app_state):
    app, _ = app_state
    with TestClient(app, client=PHONE) as c:
        assert c.get("/").status_code == 200  # the UI itself loads (login screen)
        assert c.get("/api/jobs").status_code == 401
        assert c.get("/api/health").status_code == 200
        st = c.get("/api/auth/status").json()
        assert st == {"password_set": False, "trusted": False, "authenticated": False}
        assert c.post("/api/auth/setup", json={"password": "abc"}).status_code == 400  # too short
        r = c.post("/api/auth/setup", json={"password": "s3cret-pw"})
        assert r.status_code == 200
        assert "httponly" in r.headers["set-cookie"].lower()
        assert c.get("/api/jobs").status_code == 200  # logged in by the setup
        # A second setup is refused (no takeover once a password exists).
        assert c.post("/api/auth/setup", json={"password": "other-pw"}).status_code == 409


def test_login_logout_and_throttle(app_state):
    app, state = app_state
    state.auth.set_password("s3cret-pw")
    with TestClient(app, client=PHONE) as c:
        assert c.get("/api/jobs").status_code == 401
        for _ in range(5):
            assert c.post("/api/auth/login", json={"password": "nope"}).status_code == 401
        assert c.post("/api/auth/login", json={"password": "s3cret-pw"}).status_code == 429
        state.auth.record_success(PHONE[0])  # (time passes)
        assert c.post("/api/auth/login", json={"password": "s3cret-pw"}).status_code == 200
        assert c.get("/api/jobs").status_code == 200
        c.post("/api/auth/logout")
        assert c.get("/api/jobs").status_code == 401


def test_password_change_logs_out_other_devices(app_state):
    app, state = app_state
    state.auth.set_password("s3cret-pw")
    b = TestClient(app, client=("192.168.1.51", 1))  # 2nd device (no 2nd lifespan)
    with TestClient(app, client=PHONE) as a:
        a.post("/api/auth/login", json={"password": "s3cret-pw"})
        b.post("/api/auth/login", json={"password": "s3cret-pw"})
        assert a.post("/api/auth/password", json={"current": "bad", "new": "n3w-pass"}).status_code == 401
        r = a.post("/api/auth/password", json={"current": "s3cret-pw", "new": "n3w-pass"})
        assert r.status_code == 200
        assert a.get("/api/jobs").status_code == 200  # this device stays in
        assert b.get("/api/jobs").status_code == 401  # the other one is out


def test_websocket_requires_login(app_state):
    app, state = app_state
    state.auth.set_password("s3cret-pw")
    with TestClient(app, client=PHONE) as c:
        with pytest.raises(WebSocketDisconnect) as exc, c.websocket_connect("/ws") as ws:
            ws.receive_json()
        assert exc.value.code == 4401
        c.post("/api/auth/login", json={"password": "s3cret-pw"})
        with c.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
