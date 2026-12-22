"""FastAPI application: wiring, lifespan and static frontend."""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import sysstats
from .api import (
    routes_auth,
    routes_jobs,
    routes_library,
    routes_logs,
    routes_preview,
    routes_scan,
    routes_settings,
    routes_system,
    ws,
)
from .auth import AuthMiddleware
from .config import get_settings
from .deps import AppState, build_app_state

_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    state: AppState | None = getattr(app.state, "app", None)
    if state is None:
        state = build_app_state()
        app.state.app = state
    await state.job_manager.start()
    sys_task = asyncio.create_task(sysstats.broadcast_loop(state.broadcaster))
    try:
        yield
    finally:
        sys_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sys_task
        await state.job_manager.stop()
        state.db.close()


def create_app(state: AppState | None = None) -> FastAPI:
    app = FastAPI(title="VideoLibraryOptimizer", lifespan=lifespan)
    if state is not None:
        app.state.app = state
    app.add_middleware(
        AuthMiddleware, get_auth=lambda: getattr(getattr(app.state, "app", None), "auth", None)
    )
    app.include_router(routes_auth.router)
    app.include_router(routes_scan.router)
    app.include_router(routes_library.router)
    app.include_router(routes_jobs.router)
    app.include_router(routes_preview.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_logs.router)
    app.include_router(routes_system.router)
    app.include_router(ws.router)

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    if _FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="frontend")

    return app


app = create_app()


def run(argv: list[str] | None = None) -> None:
    """Entry point shared by every launcher (``vlo``, start.sh, start.bat...).

    Same behaviour on every OS: warn if ffmpeg is missing, optionally open the
    browser, then serve. Never ``--reload``: a reload during an encode would kill
    ffmpeg mid-file.
    """
    import argparse
    import threading
    import webbrowser

    import uvicorn

    parser = argparse.ArgumentParser(prog="vlo", description="VideoLibraryOptimizer")
    parser.add_argument("--open-browser", action="store_true",
                        help="ouvrir l'interface dans le navigateur au démarrage")
    parser.add_argument("--supervise", action="store_true",
                        help="relancer automatiquement le serveur s'il plante ou ne répond plus")
    parser.add_argument("--set-password", action="store_true",
                        help="définir le mot de passe d'accès depuis les autres appareils, puis quitter")
    parser.add_argument("--reset-password", action="store_true",
                        help="supprimer le mot de passe (oublié), puis quitter")
    args = parser.parse_args(argv)

    if args.set_password or args.reset_password:
        raise SystemExit(_password_cli(set_new=args.set_password))

    s = get_settings()
    url = f"http://{s.host}:{s.port}"
    ffmpeg, ffprobe = s.resolve_binaries()
    if not (Path(ffmpeg).is_file() and Path(ffprobe).is_file()):
        print("[VLO] ATTENTION : ffmpeg/ffprobe introuvable (l'encodage échouera).")
    print(f"[VLO] Démarrage sur {url} — Ctrl+C pour arrêter.")
    if s.host not in ("127.0.0.1", "localhost", "::1"):
        print("[VLO] Accessible depuis le réseau : les autres appareils devront se connecter.")
    if args.open_browser:
        threading.Timer(2.0, webbrowser.open, args=(url,)).start()
    if args.supervise:
        from .supervisor import supervise

        raise SystemExit(supervise(s.host, s.port))
    uvicorn.run("vlo.main:app", host=s.host, port=s.port, reload=False)



def _password_cli(*, set_new: bool) -> int:
    """``--set-password`` / ``--reset-password`` (works while the app is running)."""
    import getpass

    state = build_app_state()
    try:
        if not set_new:
            state.auth.clear_password()
            print("[VLO] Mot de passe supprimé : le prochain appareil connecté en choisira un.")
            return 0
        pw = getpass.getpass("Nouveau mot de passe : ")
        if pw != getpass.getpass("Confirme : "):
            print("[VLO] Les deux saisies diffèrent, rien n'a changé.")
            return 1
        try:
            state.auth.set_password(pw)
        except ValueError as exc:
            print(f"[VLO] {exc}")
            return 1
        print("[VLO] Mot de passe enregistré ; les appareils connectés devront se reconnecter.")
        return 0
    finally:
        state.db.close()


if __name__ == "__main__":
    run()
