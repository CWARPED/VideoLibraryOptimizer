"""Tiny JSON-over-HTTP client (standard library only)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

# Generous: a NAS waking its disks, or a Sonarr left idle, answers after
# 10-20 s. A wrong address still fails at once (connection refused).
TIMEOUT_S = 30.0
_USER_AGENT = "VideoLibraryOptimizer"


class IntegrationError(Exception):
    """A call to another program failed. ``code`` is stable and translated by
    the UI: ``invalid_url``, ``unreachable``, ``unauthorized``, ``not_found``,
    ``http_error``, ``bad_response``."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def join_url(base: str, path: str, params: dict[str, Any] | None = None) -> str:
    """``base`` (with or without trailing slash, may carry a sub-path such as
    ``/sonarr``) + ``path`` + query string."""
    base = (base or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise IntegrationError("invalid_url", base)
    url = base + "/" + path.lstrip("/")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def request_json(method: str, url: str, *, headers: dict[str, str] | None = None,
                 body: Any = None, timeout: float = TIMEOUT_S) -> Any:
    """Send a request, return the decoded JSON answer (``None`` when the body is
    empty or not JSON). Raises :class:`IntegrationError`."""
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": _USER_AGENT, **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    try:
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    except ValueError as exc:
        raise IntegrationError("invalid_url", str(exc)) from exc
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise IntegrationError("unauthorized", f"HTTP {exc.code}") from exc
        if exc.code == 404:
            raise IntegrationError("not_found", "HTTP 404") from exc
        raise IntegrationError("http_error", f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise IntegrationError("unreachable", str(reason)) from exc
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None
