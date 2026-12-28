"""Sonarr and Radarr: ask them to re-read a series/movie folder after a file
was replaced, so they show the new size/codec and do not flag the file as
missing when its name changed."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .http import TIMEOUT_S, IntegrationError, join_url, request_json
from .paths import folder_names, split_path

Requester = Callable[..., Any]
_LIST_TIMEOUT_S = 90.0

# kind -> (list endpoint, command name, id field of the command)
_KINDS = {
    "sonarr": ("series", "RescanSeries", "seriesId"),
    "radarr": ("movie", "RescanMovie", "movieId"),
}


class ArrClient:
    def __init__(self, kind: str, url: str, api_key: str,
                 request: Requester = request_json) -> None:
        if kind not in _KINDS:
            raise ValueError(kind)
        self.kind = kind
        self._url, self._key, self._request = url, api_key.strip(), request

    def _call(self, method: str, path: str, body: Any = None,
              timeout: float = TIMEOUT_S) -> Any:
        return self._request(method, join_url(self._url, "/api/v3/" + path.lstrip("/")),
                             headers={"X-Api-Key": self._key}, body=body, timeout=timeout)

    def check(self) -> str:
        """``"Sonarr 4.0.9"`` (raises :class:`IntegrationError`)."""
        data = self._call("GET", "system/status")
        if not isinstance(data, dict) or "version" not in data:
            raise IntegrationError("bad_response", f"not a {self.kind} server")
        name = str(data.get("appName") or self.kind.capitalize())
        if name.lower() != self.kind:
            raise IntegrationError("bad_response", f"this is {name}, not {self.kind}")
        return f"{name} {data['version']}"

    def _index(self) -> dict[str, int]:
        """Folder name (lower-case) of each series/movie -> its id."""
        # The whole list (several MB): a Sonarr left idle took more than 10 s once.
        items = self._call("GET", _KINDS[self.kind][0], timeout=_LIST_TIMEOUT_S) or []
        out: dict[str, int] = {}
        for it in items:
            segs = split_path(it.get("path") or "")
            if segs and it.get("id") is not None:
                out[segs[-1].lower()] = int(it["id"])
        return out

    def rescan(self, local_files: list[str]) -> dict:
        """Rescan the series/movies these files belong to (matched by folder
        name, so paths may differ between the two machines). Returns
        ``{"rescanned": n, "unmatched": n}``."""
        index = self._index()
        ids: dict[int, None] = {}
        unmatched = 0
        for f in local_files:
            hit = next((index[n] for n in folder_names(f) if n in index), None)
            if hit is None:
                unmatched += 1
            else:
                ids[hit] = None
        _, command, field = _KINDS[self.kind]
        for item_id in ids:
            self._call("POST", "command", {"name": command, field: item_id})
        return {"rescanned": len(ids), "unmatched": unmatched}
