"""Simple mode: best-yield files within a time budget."""

from __future__ import annotations

from vlo.jobs.planner import PlanItem, duration, pick

H = 3600.0
GB = 10**9


def _ids(items):
    return [it.id for it in items]


def test_takes_the_best_yield_first():
    items = [
        PlanItem(1, 10 * GB, 2 * H),   # 5 GB/h
        PlanItem(2, 9 * GB, 1 * H),    # 9 GB/h
        PlanItem(3, 2 * GB, 1 * H),    # 2 GB/h
    ]
    assert _ids(pick(items, 3 * H)) == [2, 1]
    assert _ids(pick(items, 10 * H)) == [2, 1, 3]


def test_skips_a_file_too_long_and_fills_with_shorter_ones():
    items = [
        PlanItem(1, 30 * GB, 5 * H),   # 6 GB/h but longer than the budget
        PlanItem(2, 4 * GB, 1 * H),
        PlanItem(3, 3 * GB, 1 * H),
    ]
    assert _ids(pick(items, 2 * H)) == [2, 3]


def test_nothing_fits_or_nothing_to_gain():
    assert pick([PlanItem(1, GB, 2 * H)], 1 * H) == []
    assert pick([PlanItem(1, 0, H), PlanItem(2, GB, 0)], 10 * H) == []
    assert pick([], 10 * H) == []
    assert pick([PlanItem(1, GB, H)], 0) == []


def test_parallel_slots_double_the_room_but_the_schedule_must_fit():
    items = [PlanItem(i, (10 - i) * GB, 1 * H) for i in range(6)]
    assert len(pick(items, 2 * H, parallel=1)) == 2
    chosen = pick(items, 2 * H, parallel=2)
    assert _ids(chosen) == [0, 1, 2, 3]
    assert duration(chosen, 2) <= 2 * H
    # Two 1.5 h files on two slots leave no slot long enough for a third one.
    odd = [PlanItem(1, 9 * GB, 1.5 * H), PlanItem(2, 8 * GB, 1.5 * H), PlanItem(3, 3 * GB, 1 * H)]
    chosen = pick(odd, 2 * H, parallel=2)
    assert _ids(chosen) == [1, 2]
    assert duration(chosen, 2) <= 2 * H
