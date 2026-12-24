"""Notifications: ntfy, Discord, Telegram. One short message per event."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from typing import Any

from .http import IntegrationError, request_json

Requester = Callable[..., Any]
APP = "VideoLibraryOptimizer"

_TEXTS = {
    "fr": {
        "done_title": "File terminée",
        "encoded_one": "{n} fichier encodé", "encoded_many": "{n} fichiers encodés",
        "failed_one": "{n} échec", "failed_many": "{n} échecs",
        "awaiting": "{n} à valider",
        "auto": "remplacement automatique",
        "failed_title": "Échec d'un encodage",
        "test_title": "Test",
        "test_body": "Les notifications fonctionnent.",
        "gb": "Go", "mb": "Mo",
    },
    "en": {
        "done_title": "Queue finished",
        "encoded_one": "{n} file encoded", "encoded_many": "{n} files encoded",
        "failed_one": "{n} failure", "failed_many": "{n} failures",
        "awaiting": "{n} to confirm",
        "auto": "replaced automatically",
        "failed_title": "An encode failed",
        "test_title": "Test",
        "test_body": "Notifications are working.",
        "gb": "GB", "mb": "MB",
    },
}


def _texts(lang: str) -> dict[str, str]:
    return _TEXTS.get(lang, _TEXTS["en"])


def _size(n: int, tx: dict[str, str]) -> str:
    return f"{n / 1e9:.1f} {tx['gb']}" if n >= 1e9 else f"{n / 1e6:.0f} {tx['mb']}"


def _count(n: int, key: str, tx: dict[str, str], lang: str) -> str:
    many = n > 1 if lang == "fr" else n != 1
    return tx[f"{key}_{'many' if many else 'one'}"].format(n=n)


def build_message(event: str, details: dict, lang: str = "fr") -> tuple[str, str] | None:
    """(title, text) for an event, or ``None`` when there is nothing to say."""
    tx = _texts(lang)
    if event == "queue_done":
        parts = []
        if details.get("ok"):
            parts.append(f"{_count(details['ok'], 'encoded', tx, lang)} "
                         f"(−{_size(details.get('gain', 0), tx)})")
        if details.get("failed"):
            parts.append(_count(details["failed"], "failed", tx, lang))
        if details.get("auto_confirm"):
            if details.get("ok"):
                parts.append(tx["auto"])
        elif details.get("awaiting"):
            parts.append(tx["awaiting"].format(n=details["awaiting"]))
        return (tx["done_title"], " · ".join(parts)) if parts else None
    if event == "job_failed":
        return tx["failed_title"], f"{details.get('name', '?')}\n{details.get('reason', '')}".strip()
    if event == "test":
        return tx["test_title"], tx["test_body"]
    return None


def send_ntfy(topic_url: str, title: str, text: str, request: Requester = request_json) -> None:
    """``topic_url`` = ``https://ntfy.sh/my-topic`` (or a self-hosted server).
    Published as JSON on the server root, so accents in the title are safe."""
    parsed = urllib.parse.urlsplit((topic_url or "").strip())
    topic = parsed.path.strip("/")
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not topic or "/" in topic:
        raise IntegrationError("invalid_url", topic_url)
    request("POST", f"{parsed.scheme}://{parsed.netloc}/",
            body={"topic": topic, "title": f"{APP} — {title}", "message": text})


def send_discord(webhook_url: str, title: str, text: str,
                 request: Requester = request_json) -> None:
    url = (webhook_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise IntegrationError("invalid_url", url)
    request("POST", url, body={"username": APP, "content": f"**{title}**\n{text}"[:1900]})


def send_telegram(token: str, chat_id: str, title: str, text: str,
                  request: Requester = request_json) -> None:
    token, chat_id = (token or "").strip(), str(chat_id or "").strip()
    if not token or not chat_id:
        raise IntegrationError("invalid_url", "token / chat id")
    answer = request("POST", f"https://api.telegram.org/bot{token}/sendMessage",
                     body={"chat_id": chat_id, "text": f"{APP} — {title}\n{text}"})
    if isinstance(answer, dict) and answer.get("ok") is False:
        raise IntegrationError("http_error", str(answer.get("description") or ""))
