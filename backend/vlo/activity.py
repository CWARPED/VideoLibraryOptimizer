"""How much the PC is used by something else than this app.

``ActivitySampler.sample()`` returns the CPU share taken by the *other*
programs since the previous call (our own ffmpeg/ffprobe processes are
subtracted, running or frozen) and the graphics-card load. Fed to
:class:`vlo.jobs.automation.BusyDetector` when "pause while the PC is in use"
is on.
"""

from __future__ import annotations

import logging
import time

import psutil

from .oscompat.activity import gpu_busy_percent

logger = logging.getLogger("vlo.sys")


def _busy_seconds(t) -> float:
    """CPU seconds spent working (everything but idle / waiting on I/O)."""
    idle = getattr(t, "idle", 0.0) + getattr(t, "iowait", 0.0)
    return max(0.0, sum(t) - idle - getattr(t, "guest", 0.0) - getattr(t, "guest_nice", 0.0))


class ActivitySampler:
    def __init__(self) -> None:
        self._me = psutil.Process()
        self._last_t: float | None = None
        self._last_total = 0.0
        self._last_own: dict[int, float] = {}

    def _own_cpu_seconds(self) -> dict[int, float]:
        """CPU seconds of this server and all its children, by pid."""
        out: dict[int, float] = {}
        try:
            procs = [self._me, *self._me.children(recursive=True)]
        except psutil.Error:
            procs = [self._me]
        for p in procs:
            try:
                ct = p.cpu_times()
                out[p.pid] = ct.user + ct.system
            except psutil.Error:
                continue
        return out

    def sample(self) -> tuple[float | None, float | None]:
        """(CPU % of the whole machine used by other programs, GPU %).

        The CPU figure is ``None`` on the first call (it needs two readings).
        """
        now = time.monotonic()
        total = _busy_seconds(psutil.cpu_times())
        own = self._own_cpu_seconds()
        cpu: float | None = None
        if self._last_t is not None and now > self._last_t:
            capacity = (now - self._last_t) * (psutil.cpu_count(logical=True) or 1)
            # Only processes seen at both readings: a child that just exited
            # would otherwise count as someone else's work.
            ours = sum(max(0.0, v - self._last_own[pid]) for pid, v in own.items()
                       if pid in self._last_own)
            cpu = max(0.0, min(100.0, 100.0 * (total - self._last_total - ours) / capacity))
        self._last_t, self._last_total, self._last_own = now, total, own
        try:
            gpu = gpu_busy_percent()
        except Exception as exc:  # noqa: BLE001 - monitoring must never crash the app
            logger.debug("gpu load read failed: %s", exc)
            gpu = None
        return cpu, gpu
