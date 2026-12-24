"""Simple mode: which files to encode within a time budget (pure, no I/O).

The goal of the app is the most disk space freed per hour of encoding, so the
files are taken by decreasing yield (estimated gain / estimated encode time)
until the budget is full. A file too long for what is left is skipped and
shorter ones are tried, so the budget is not wasted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .estimate import schedule


@dataclass(slots=True, frozen=True)
class PlanItem:
    id: int
    gain_bytes: int
    seconds: float  # encode time of this file with `parallel` encodes running

    @property
    def yield_(self) -> float:
        return self.gain_bytes / self.seconds


def duration(items: Sequence[PlanItem], parallel: int) -> float:
    """Time to encode ``items`` in this order on ``parallel`` slots."""
    _, ends = schedule([], [it.seconds for it in items], max(1, parallel))
    return max(ends, default=0.0)


def pick(items: Sequence[PlanItem], budget_s: float, parallel: int = 1) -> list[PlanItem]:
    """Best-yield files that fit in ``budget_s``, best first."""
    parallel = max(1, parallel)
    usable = [it for it in items if it.seconds > 0 and it.gain_bytes > 0]
    ranked = sorted(usable, key=lambda it: (-it.yield_, it.id))
    capacity = budget_s * parallel
    chosen: list[PlanItem] = []
    used = 0.0
    for it in ranked:
        if it.seconds > budget_s or used + it.seconds > capacity:
            continue
        chosen.append(it)
        used += it.seconds
    # Slots never pack perfectly (two long files on two slots, then a short
    # one): drop the least profitable files until the real schedule fits.
    while chosen and duration(chosen, parallel) > budget_s:
        chosen.pop()
    return chosen
