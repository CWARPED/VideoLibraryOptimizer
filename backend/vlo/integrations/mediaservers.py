"""Plex and Jellyfin/Emby: make them notice a replaced file right away
(otherwise they keep the old size/codec until their next scheduled scan)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .http import IntegrationError, join_url, request_json
from .paths import remap, remap_dir

Requester = Callable[..., Any]


class PlexClient:
    def __init__(self, url: str, token: str, request: Requester = request_json) -> None:
        self._url, self._token, self._request = url, token.strip(), request

    def _get(self, endpoint: str, **params: str) -> Any:
        return self._request("GET", join_url(self._url, endpoint, params or None),
                             headers={"X-Plex-Token": self._token})

    def check(self) -> str:
        """Server name (raises :class:`IntegrationError` when unreachable/refused)."""
        data = self._get("/")
        mc = (data or {}).get("MediaContainer") if isinstance(data, dict) else None
        if not isinstance(mc, dict):
            raise IntegrationError("bad_response", "not a Plex server")
        return str(mc.get("friendlyName") or "Plex")

    def sections(self) -> list[tuple[str, list[str]]]:
        """[(section key, [folders])] of every library."""
        data = self._get("/library/sections")
        dirs = ((data or {}).get("MediaContainer") or {}).get("Directory") or []
        return [(str(d.get("key")), [loc.get("path") for loc in d.get("Location") or []
                                     if loc.get("path")])
                for d in dirs if d.get("key") is not None]

    def refresh(self, local_dirs: list[str]) -> dict:
        """Rescan the folders that changed. A folder Plex does not know (no
        library folder with a matching name) triggers a scan of every library
        instead. Returns ``{"partial": n, "full": n}``."""
        sections = self.sections()
        partial, unmatched = 0, False
        for d in dict.fromkeys(local_dirs):
            hit = False
            for key, roots in sections:
                remote = remap_dir(d, roots)
                if remote is not None:
                    self._get(f"/library/sections/{key}/refresh", path=remote)
                    partial += 1
                    hit = True
            unmatched = unmatched or not hit
        full = 0
        if unmatched:
            for key, _ in sections:
                self._get(f"/library/sections/{key}/refresh")
                full += 1
        return {"partial": partial, "full": full}


class JellyfinClient:
    """Jellyfin, and Emby (same endpoints and the same token header)."""

    def __init__(self, url: str, api_key: str, request: Requester = request_json) -> None:
        self._url, self._key, self._request = url, api_key.strip(), request

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        # Recent Jellyfin servers refuse the legacy X-Emby-Token header (401)
        # and only read the Authorization scheme; Emby reads the legacy one.
        return self._request(method, join_url(self._url, path), body=body, headers={
            "Authorization": f'MediaBrowser Token="{self._key}"',
            "X-Emby-Token": self._key,
        })

    def check(self) -> str:
        data = self._call("GET", "/System/Info")
        if not isinstance(data, dict) or "ServerName" not in data:
            raise IntegrationError("bad_response", "not a Jellyfin/Emby server")
        return str(data["ServerName"])

    def locations(self) -> list[str]:
        data = self._call("GET", "/Library/VirtualFolders") or []
        return [loc for vf in data for loc in (vf.get("Locations") or []) if loc]

    def refresh(self, changes: list[tuple[str, str]]) -> dict:
        """``changes`` = [(old local path, new local path)]. Files the server
        knows are reported one by one; otherwise the whole library is rescanned."""
        roots = self.locations()
        updates, unmatched = [], False
        for old, new in changes:
            r_old, r_new = remap(old, roots), remap(new, roots)
            if r_new is None:
                unmatched = True
                continue
            if r_old and r_old != r_new:  # renamed (codec tag rewritten in the name)
                updates.append({"Path": r_old, "UpdateType": "Deleted"})
                updates.append({"Path": r_new, "UpdateType": "Created"})
            else:
                updates.append({"Path": r_new, "UpdateType": "Modified"})
        if updates:
            self._call("POST", "/Library/Media/Updated", {"Updates": updates})
        if unmatched:
            self._call("POST", "/Library/Refresh")
        return {"partial": len(updates), "full": 1 if unmatched else 0}
