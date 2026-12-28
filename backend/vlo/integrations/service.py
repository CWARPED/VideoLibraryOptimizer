"""Glue between the app and the optional integrations.

- after a replacement: tell Plex / Jellyfin / Sonarr / Radarr (grouped: a whole
  season replaced in a row makes one refresh, not twenty);
- on queue events: send the notifications;
- "Test" buttons of the settings screen.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from typing import Any

from . import notify
from .arr import ArrClient
from .http import IntegrationError, request_json
from .mediaservers import JellyfinClient, PlexClient

logger = logging.getLogger("vlo.integrations")

# Settings keys (all strings unless noted), also the fields of the API.
KEYS = (
    "plex_url", "plex_token",
    "jellyfin_url", "jellyfin_api_key",
    "sonarr_url", "sonarr_api_key",
    "radarr_url", "radarr_api_key",
    "notify_ntfy_url", "notify_discord_webhook",
    "notify_telegram_token", "notify_telegram_chat",
)
BOOL_KEYS = ("notify_on_done", "notify_on_failure")  # default True

TARGETS = ("plex", "jellyfin", "sonarr", "radarr", "ntfy", "discord", "telegram")


class IntegrationService:
    def __init__(self, get_setting: Callable[[str, Any], Any],
                 request: Callable[..., Any] = request_json, debounce_s: float = 20.0) -> None:
        self._get = get_setting
        self._request = request
        self.debounce_s = debounce_s
        # After a replacement, a program that does not answer (busy, restarting,
        # disks asleep) is asked again after these waits before giving up.
        self.retry_delays_s: tuple[float, ...] = (20.0, 120.0)
        self._pending: list[tuple[str, str, str]] = []  # (old path, new path, kind)
        self._flush_task: asyncio.Task | None = None

    # --- configuration ---------------------------------------------------
    def config(self) -> dict[str, Any]:
        cfg: dict[str, Any] = {k: str(self._get(k, "") or "").strip() for k in KEYS}
        cfg.update({k: bool(self._get(k, True)) for k in BOOL_KEYS})
        return cfg

    def language(self) -> str:
        return str(self._get("language", "fr") or "fr")

    @staticmethod
    def enabled(cfg: dict[str, Any]) -> dict[str, bool]:
        return {
            "plex": bool(cfg["plex_url"] and cfg["plex_token"]),
            "jellyfin": bool(cfg["jellyfin_url"] and cfg["jellyfin_api_key"]),
            "sonarr": bool(cfg["sonarr_url"] and cfg["sonarr_api_key"]),
            "radarr": bool(cfg["radarr_url"] and cfg["radarr_api_key"]),
            "ntfy": bool(cfg["notify_ntfy_url"]),
            "discord": bool(cfg["notify_discord_webhook"]),
            "telegram": bool(cfg["notify_telegram_token"] and cfg["notify_telegram_chat"]),
        }

    # --- after a replacement ----------------------------------------------
    def file_replaced(self, old_path: str, new_path: str, kind: str) -> None:
        """Queue a refresh for this file (``kind`` = "movie" / "episode" / "")."""
        on = self.enabled(self.config())
        if not any(on[t] for t in ("plex", "jellyfin", "sonarr", "radarr")):
            return
        self._pending.append((old_path, new_path, kind))
        if self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._flush_later(), name="vlo-integrations")

    async def _flush_later(self) -> None:
        # Wait for a quiet moment: replacements of a batch follow each other.
        # Files replaced while a refresh runs (it can wait on a slow program)
        # are taken by the next turn, not left until another replacement.
        while self._pending:
            seen = -1
            while seen != len(self._pending):
                seen = len(self._pending)
                await asyncio.sleep(self.debounce_s)
            items, self._pending = self._pending, []
            await asyncio.to_thread(self.refresh_now, items)

    async def drain(self) -> None:
        """Wait for the pending refresh (tests, shutdown)."""
        if self._flush_task is not None:
            await self._flush_task

    def refresh_now(self, items: list[tuple[str, str, str]]) -> dict[str, Any]:
        """Blocking: notify every configured program. Returns what each did
        (or its error code); never raises."""
        cfg = self.config()
        on = self.enabled(cfg)
        new_files = [new for _, new, _ in items]
        dirs = list(dict.fromkeys(os.path.dirname(n) for n in new_files))
        jobs: dict[str, Callable[[], Any]] = {}
        if on["plex"]:
            jobs["plex"] = lambda: PlexClient(
                cfg["plex_url"], cfg["plex_token"], self._request).refresh(dirs)
        if on["jellyfin"]:
            jobs["jellyfin"] = lambda: JellyfinClient(
                cfg["jellyfin_url"], cfg["jellyfin_api_key"], self._request,
            ).refresh([(old, new) for old, new, _ in items])
        for target, wanted in (("sonarr", "episode"), ("radarr", "movie")):
            files = [new for _, new, kind in items if kind in (wanted, "")]
            if on[target] and files:
                jobs[target] = (lambda t=target, f=files: ArrClient(
                    t, cfg[f"{t}_url"], cfg[f"{t}_api_key"], self._request).rescan(f))
        return self._run_all(jobs, self.retry_delays_s)

    # --- notifications ------------------------------------------------------
    def notify(self, event: str, details: dict) -> dict[str, Any]:
        """Blocking: send ``event`` to every configured channel."""
        cfg = self.config()
        if event == "queue_done" and not cfg["notify_on_done"]:
            return {}
        if event == "job_failed" and not cfg["notify_on_failure"]:
            return {}
        msg = notify.build_message(event, details, self.language())
        if msg is None:
            return {}
        return self._run_all(self._senders(cfg, self.enabled(cfg), *msg))

    def notify_soon(self, event: str, details: dict) -> None:
        """Non-blocking variant for the event loop (the queue must not wait)."""
        on = self.enabled(self.config())
        if not any(on[t] for t in ("ntfy", "discord", "telegram")):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.notify(event, details)
            return
        loop.run_in_executor(None, self.notify, event, details)

    def _senders(self, cfg: dict[str, Any], on: dict[str, bool], title: str,
                 text: str) -> dict[str, Callable[[], Any]]:
        jobs: dict[str, Callable[[], Any]] = {}
        if on["ntfy"]:
            jobs["ntfy"] = lambda: notify.send_ntfy(
                cfg["notify_ntfy_url"], title, text, self._request)
        if on["discord"]:
            jobs["discord"] = lambda: notify.send_discord(
                cfg["notify_discord_webhook"], title, text, self._request)
        if on["telegram"]:
            jobs["telegram"] = lambda: notify.send_telegram(
                cfg["notify_telegram_token"], cfg["notify_telegram_chat"], title, text,
                self._request)
        return jobs

    # --- "Test" buttons ---------------------------------------------------------
    def test(self, target: str, values: dict[str, Any]) -> dict[str, Any]:
        """Check one integration with the values typed in the form (not saved
        yet). ``{"ok": True, "detail": "<server name>"}`` or
        ``{"ok": False, "error": "<code>", "detail": "..."}``."""
        cfg = {**self.config(), **{k: str(v or "").strip() for k, v in values.items() if k in KEYS}}
        on = self.enabled(cfg)
        if target not in TARGETS:
            return {"ok": False, "error": "invalid_url", "detail": target}
        if not on[target]:
            return {"ok": False, "error": "missing", "detail": ""}
        try:
            if target == "plex":
                detail = PlexClient(cfg["plex_url"], cfg["plex_token"], self._request).check()
            elif target == "jellyfin":
                detail = JellyfinClient(
                    cfg["jellyfin_url"], cfg["jellyfin_api_key"], self._request).check()
            elif target in ("sonarr", "radarr"):
                detail = ArrClient(target, cfg[f"{target}_url"], cfg[f"{target}_api_key"],
                                   self._request).check()
            else:
                title, text = notify.build_message("test", {}, self.language())  # type: ignore[misc]
                self._senders(cfg, {t: t == target for t in TARGETS}, title, text)[target]()
                detail = ""
        except IntegrationError as exc:
            return {"ok": False, "error": exc.code, "detail": exc.detail}
        return {"ok": True, "detail": detail}

    @staticmethod
    def _run_all(jobs: dict[str, Callable[[], Any]],
                 retry_delays_s: tuple[float, ...] = ()) -> dict[str, Any]:
        """Run each job; never raises. With ``retry_delays_s``, the jobs whose
        program did not answer (unreachable, server error) are run again after
        each wait; a refused key or a wrong address is not retried."""
        results: dict[str, Any] = {}
        todo = dict(jobs)
        for wait in (0.0, *retry_delays_s):
            if wait:
                time.sleep(wait)
            again: dict[str, Callable[[], Any]] = {}
            for name, fn in todo.items():
                try:
                    results[name] = fn()
                    logger.info("%s: %s", name, results[name] if results[name] is not None else "ok")
                except IntegrationError as exc:
                    results[name] = {"error": exc.code}
                    logger.warning("%s: %s", name, exc)
                    if exc.code in ("unreachable", "http_error"):
                        again[name] = fn
                except Exception as exc:  # noqa: BLE001 - optional feature, never fatal
                    results[name] = {"error": "bad_response"}
                    logger.warning("%s: unexpected answer (%s)", name, exc)
            todo = again
            if not todo:
                break
        return results
