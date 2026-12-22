"""Password protection for access from other devices (phone, other PC...).

Model, kept deliberately simple for a single-user home tool:

* One password. Only a salted scrypt hash is stored (``setting`` table).
* Requests coming from the PC itself (``trusted_hosts``, loopback by default)
  never need it: the app stays as convenient as before on the machine it runs on.
* Any other client must log in once per device; it then gets an HttpOnly,
  SameSite=Strict cookie valid ``session_days`` days. Only a hash of the cookie
  token is stored, so a copy of the database cannot be used to log in.
* Until a password exists, other devices only see a "choose a password" screen:
  nothing in the library can be read or changed before it is set.
* Login attempts are throttled per client address.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from typing import Any

from .storage.db import Database
from .storage.repo_settings import SettingsRepo

COOKIE_NAME = "vlo_session"
_HASH_KEY = "auth_password_hash"
MIN_PASSWORD_LEN = 6

# scrypt parameters (~50 ms, 16 MiB on a desktop CPU).
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_hex, dk_hex = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=len(dk_hex) // 2,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), dk_hex)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(
        self,
        db: Database,
        settings_repo: SettingsRepo,
        *,
        trusted_hosts: list[str],
        session_days: int,
        now_fn: Callable[[], float] = time.time,
    ) -> None:
        self._db = db
        self._repo = settings_repo
        self._trusted = set(trusted_hosts)
        self._session_s = max(1, session_days) * 86400
        self._now = now_fn
        self._fails: dict[str, list[float]] = {}

    # --- password ----------------------------------------------------------
    def password_set(self) -> bool:
        return bool(self._repo.get(_HASH_KEY))

    def check_password(self, password: str) -> bool:
        stored = self._repo.get(_HASH_KEY)
        return bool(stored) and verify_password(password, stored)

    def set_password(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LEN:
            raise ValueError(f"mot de passe trop court ({MIN_PASSWORD_LEN} caractères minimum)")
        self._repo.set(_HASH_KEY, hash_password(password))
        self.revoke_all()  # every device must log in again with the new one

    def clear_password(self) -> None:
        with self._db.lock:
            self._db.conn.execute("DELETE FROM setting WHERE key = ?", (_HASH_KEY,))
            self._db.conn.commit()
        self.revoke_all()

    # --- clients -------------------------------------------------------------
    def is_trusted(self, client_host: str | None) -> bool:
        return client_host in self._trusted

    def throttled(self, client: str) -> float:
        """Seconds to wait before this client may try again (0 = allowed)."""
        now = self._now()
        recent = [t for t in self._fails.get(client, []) if now - t < 300]
        self._fails[client] = recent
        if len(recent) < 5:
            return 0.0
        # 5 failures in 5 min: wait 30 s after the last one, doubling after that.
        wait = 30 * 2 ** (len(recent) - 5)
        return max(0.0, recent[-1] + min(wait, 300) - now)

    def record_failure(self, client: str) -> None:
        self._fails.setdefault(client, []).append(self._now())

    def record_success(self, client: str) -> None:
        self._fails.pop(client, None)

    # --- sessions ------------------------------------------------------------
    def create_session(self, client: str | None) -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO auth_session (token_hash, created_at, last_seen, expires_at, client)"
                " VALUES (?, ?, ?, ?, ?)",
                (_token_hash(token), now, now, now + self._session_s, client),
            )
            self._db.conn.execute("DELETE FROM auth_session WHERE expires_at < ?", (now,))
            self._db.conn.commit()
        return token, self._session_s

    def session_valid(self, token: str | None) -> bool:
        if not token:
            return False
        now = self._now()
        th = _token_hash(token)
        with self._db.lock:
            row = self._db.conn.execute(
                "SELECT expires_at, last_seen FROM auth_session WHERE token_hash = ?", (th,)
            ).fetchone()
            if row is None or row["expires_at"] < now:
                return False
            if now - row["last_seen"] > 3600:  # sliding expiry, at most one write/hour
                self._db.conn.execute(
                    "UPDATE auth_session SET last_seen = ?, expires_at = ? WHERE token_hash = ?",
                    (now, now + self._session_s, th),
                )
                self._db.conn.commit()
        return True

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        with self._db.lock:
            self._db.conn.execute(
                "DELETE FROM auth_session WHERE token_hash = ?", (_token_hash(token),)
            )
            self._db.conn.commit()

    def revoke_all(self) -> None:
        with self._db.lock:
            self._db.conn.execute("DELETE FROM auth_session")
            self._db.conn.commit()

    # --- request decision ---------------------------------------------------------
    def allowed(self, client_host: str | None, token: str | None) -> bool:
        if self.is_trusted(client_host):
            return True
        return self.password_set() and self.session_valid(token)

    def status(self, client_host: str | None, token: str | None) -> dict[str, Any]:
        return {
            "password_set": self.password_set(),
            "trusted": self.is_trusted(client_host),
            "authenticated": self.allowed(client_host, token),
        }


# --- ASGI middleware ------------------------------------------------------------------
_OPEN_PATHS = ("/api/auth/", "/api/health")


def _cookie(scope: dict, name: str) -> str | None:
    for k, v in scope.get("headers", []):
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                key, _, val = part.strip().partition("=")
                if key == name:
                    return val
    return None


class AuthMiddleware:
    """Blocks ``/api/*`` and ``/ws`` for clients that are neither trusted nor logged in.

    The static frontend stays reachable (it holds no data) so the login screen
    can load. A plain ASGI middleware so it also covers the WebSocket.
    """

    def __init__(self, app, get_auth: Callable[[], AuthService | None]) -> None:
        self.app = app
        self._get_auth = get_auth

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path: str = scope.get("path", "")
        protected = path == "/ws" or (path.startswith("/api/") and not path.startswith(_OPEN_PATHS))
        if not protected:
            return await self.app(scope, receive, send)
        auth = self._get_auth()
        client = (scope.get("client") or (None,))[0]
        if auth is not None and auth.allowed(client, _cookie(scope, COOKIE_NAME)):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 4401})
            return
        body = b'{"detail":"authentification requise"}'
        await send({
            "type": "http.response.start", "status": 401,
            "headers": [(b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
