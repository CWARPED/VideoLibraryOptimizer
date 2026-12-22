"""When the queue is allowed to encode (pure, no I/O).

Two independent rules can hold the queue back; while held, running encodes are
frozen and nothing new starts, and everything resumes by itself afterwards:

- a daily **time window** ("only between 23:00 and 07:00");
- **the PC is in use**: other programs take a good share of the CPU, or the
  graphics card is busy (a game, a render). The detector has a hysteresis so a
  short burst does not freeze the encodes and they do not flap on and off.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HOLD_SCHEDULE = "schedule"
HOLD_BUSY = "busy"

_HM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

# Sensitivity -> (CPU % used by other programs, GPU %) above which the PC counts
# as "in use". CPU is a share of the whole machine: 15 % of 16 cores = 2.4 cores.
SENSITIVITY = {
    "low": (30.0, 70.0),
    "normal": (15.0, 40.0),
    "high": (7.0, 20.0),
}
ENTER_S = 20.0     # load must last this long before the encodes are frozen
LEAVE_S = 180.0    # and stay away this long before they resume
LEAVE_RATIO = 0.6  # "away" = below 60 % of the threshold


def is_hm(value: str) -> bool:
    return bool(_HM.match(value or ""))


def parse_hm(value: str) -> int:
    """``"23:05"`` -> minutes since midnight (ValueError when malformed)."""
    m = _HM.match(value or "")
    if not m:
        raise ValueError(f"invalid time: {value!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


def in_window(now_min: int, start_min: int, end_min: int) -> bool:
    """True when ``now`` is inside [start, end). The window may cross midnight
    (23:00 -> 07:00); start == end means the whole day."""
    if start_min == end_min:
        return True
    if start_min < end_min:
        return start_min <= now_min < end_min
    return now_min >= start_min or now_min < end_min


@dataclass(slots=True)
class AutoConfig:
    schedule_enabled: bool = False
    schedule_start: str = "23:00"
    schedule_end: str = "07:00"
    pause_when_busy: bool = False
    busy_sensitivity: str = "normal"

    @property
    def active(self) -> bool:
        return self.schedule_enabled or self.pause_when_busy


class BusyDetector:
    """Turns load samples into a steady "the PC is in use" flag."""

    def __init__(self, enter_s: float = ENTER_S, leave_s: float = LEAVE_S) -> None:
        self._enter_s, self._leave_s = enter_s, leave_s
        self.busy = False
        self._above_since: float | None = None
        self._below_since: float | None = None

    def reset(self) -> None:
        self.busy = False
        self._above_since = self._below_since = None

    def update(self, other_cpu_pct: float | None, gpu_pct: float | None, now: float,
               sensitivity: str = "normal") -> bool:
        cpu_max, gpu_max = SENSITIVITY.get(sensitivity, SENSITIVITY["normal"])
        cpu, gpu = other_cpu_pct or 0.0, gpu_pct or 0.0
        above = cpu >= cpu_max or gpu >= gpu_max
        below = cpu < cpu_max * LEAVE_RATIO and gpu < gpu_max * LEAVE_RATIO
        if not self.busy:
            self._above_since = (self._above_since or now) if above else None
            if self._above_since is not None and now - self._above_since >= self._enter_s:
                self.busy, self._below_since = True, None
        else:
            self._below_since = (self._below_since or now) if below else None
            if self._below_since is not None and now - self._below_since >= self._leave_s:
                self.busy, self._above_since = False, None
        return self.busy


def hold_reason(cfg: AutoConfig, now_min: int, busy: bool) -> str | None:
    """Why the queue must wait right now (None = it may run). The schedule wins:
    outside the window the PC's load does not matter."""
    if cfg.schedule_enabled:
        try:
            start, end = parse_hm(cfg.schedule_start), parse_hm(cfg.schedule_end)
        except ValueError:
            start = end = 0  # malformed setting: never block the queue because of it
        if not in_window(now_min, start, end):
            return HOLD_SCHEDULE
    if cfg.pause_when_busy and busy:
        return HOLD_BUSY
    return None
