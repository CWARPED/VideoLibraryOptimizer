"""System stats: CPU %, memory, and best-effort CPU temperature.

CPU load and memory come from ``psutil`` (reliable, in-process, every OS). The
CPU temperature is OS-specific and read through :mod:`vlo.oscompat.sensors`;
when no source is available it is ``None`` and the UI shows it as unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import time

import psutil

from .oscompat.sensors import read_cpu_temperature

logger = logging.getLogger("vlo.sys")

_TEMP_TTL_OK = 6.0     # re-read cadence once a source is found
_TEMP_TTL_MISS = 60.0  # back off when no source is present (avoid futile spawns)
_temp_cache: dict = {"value": None, "source": None, "at": -1e9}


def cpu_temperature() -> tuple[float | None, str | None]:
    """Cached best-effort CPU temperature in °C (backs off when unavailable)."""
    now = time.monotonic()
    ttl = _TEMP_TTL_OK if _temp_cache["value"] is not None else _TEMP_TTL_MISS
    if now - _temp_cache["at"] < ttl:
        return _temp_cache["value"], _temp_cache["source"]
    val, src = read_cpu_temperature()
    _temp_cache.update(value=val, source=src, at=now)
    return val, src


def prime() -> None:
    """Prime psutil's cpu_percent so the first real sample isn't 0.0."""
    try:
        psutil.cpu_percent(interval=None)
    except Exception as exc:  # noqa: BLE001 - monitoring must never crash the app
        logger.debug("cpu_percent priming failed: %s", exc)


def sample() -> dict:
    """One system snapshot. ``cpu_percent`` is the load since the previous call."""
    vm = psutil.virtual_memory()
    temp, temp_src = cpu_temperature()
    return {
        "cpu_percent": round(psutil.cpu_percent(interval=None), 1),
        "cpu_count": psutil.cpu_count(logical=True),
        "mem_percent": round(vm.percent, 1),
        "mem_used_bytes": vm.used,
        "mem_total_bytes": vm.total,
        "temp_c": temp,
        "temp_source": temp_src,
    }


async def broadcast_loop(broadcaster, interval: float = 2.0) -> None:
    """Publish a ``{"type": "system", ...}`` snapshot every ``interval`` seconds."""
    prime()
    await asyncio.sleep(1.0)
    while True:
        try:
            data = await asyncio.to_thread(sample)
            broadcaster.publish({"type": "system", **data})
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("system stats sampling failed")
        await asyncio.sleep(interval)
