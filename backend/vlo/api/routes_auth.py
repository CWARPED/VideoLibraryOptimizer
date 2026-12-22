"""Login / password endpoints (always reachable: see ``vlo.auth``)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import COOKIE_NAME, AuthService
from .common import get_state

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PasswordBody(BaseModel):
    password: str


class ChangeBody(BaseModel):
    current: str | None = None
    new: str


def _auth(request: Request) -> AuthService:
    auth = get_state(request).auth
    if auth is None:
        raise HTTPException(status_code=503, detail="indisponible")
    return auth


def _client(request: Request) -> str | None:
    return request.client.host if request.client else None


def _login(response: Response, request: Request, auth: AuthService) -> None:
    token, max_age = auth.create_session(_client(request))
    response.set_cookie(
        COOKIE_NAME, token, max_age=max_age, httponly=True, samesite="strict",
        secure=request.url.scheme == "https", path="/",
    )


@router.get("/status")
async def status(request: Request):
    auth = _auth(request)
    return auth.status(_client(request), request.cookies.get(COOKIE_NAME))


@router.post("/setup")
async def setup(body: PasswordBody, request: Request, response: Response):
    """Choose the first password (only while none exists)."""
    auth = _auth(request)
    if auth.password_set():
        raise HTTPException(status_code=409, detail="un mot de passe existe déjà")
    try:
        auth.set_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _login(response, request, auth)
    return {"ok": True}


@router.post("/login")
async def login(body: PasswordBody, request: Request, response: Response):
    auth = _auth(request)
    client = _client(request) or "?"
    wait = auth.throttled(client)
    if wait > 0:
        raise HTTPException(status_code=429, detail=f"trop d'essais, réessaie dans {int(wait) + 1} s")
    if not auth.check_password(body.password):
        auth.record_failure(client)
        raise HTTPException(status_code=401, detail="mot de passe incorrect")
    auth.record_success(client)
    _login(response, request, auth)
    return {"ok": True}


@router.post("/logout")
async def logout(request: Request, response: Response):
    _auth(request).revoke(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/password")
async def change_password(body: ChangeBody, request: Request, response: Response):
    """Change the password. Logs every other device out."""
    auth = _auth(request)
    client = _client(request)
    if not auth.allowed(client, request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=401, detail="authentification requise")
    needs_current = auth.password_set() and not auth.is_trusted(client)
    if needs_current and not (body.current and auth.check_password(body.current)):
        auth.record_failure(client or "?")
        raise HTTPException(status_code=401, detail="mot de passe actuel incorrect")
    try:
        auth.set_password(body.new)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not auth.is_trusted(client):
        _login(response, request, auth)  # keep this device logged in
    return {"ok": True}
