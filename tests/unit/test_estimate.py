"""Encode time estimator (pure)."""

from __future__ import annotations

import pytest

from vlo.jobs.estimate import (
    PARALLEL_ALPHA,
    PIXEL_EXP,
    Rate,
    Sample,
    file_seconds,
    pick_rate,
    remaining_live,
    schedule,
    work_units,
)

U1080 = (1920 * 1080) ** PIXEL_EXP * 24.0  # one second of 1080p24


def _s(units_s=600, active=1200, conc=1.0, profile="Compact", preset="slow",
       ct="live_action", h=1080, codec="X265"):
    return Sample(codec, profile, preset, ct, h, U1080 * units_s, active, conc)


def test_cost_follows_resolution_fps_and_length():
    ep = work_units(1920, 1080, 25, 22 * 60)
    film4k = work_units(3840, 2160, 24, 120 * 60)
    assert film4k / ep == pytest.approx(4 ** PIXEL_EXP * (24 / 25) * (120 / 22))
    assert 3 < 4 ** PIXEL_EXP < 4


def test_samples_at_the_same_parallelism_are_preferred():
    alone = [_s(active=1000, conc=1) for _ in range(3)]
    paired = [_s(active=1200, conc=2) for _ in range(3)]
    kw = {"codec": "X265", "profile": "Compact", "preset": "slow", "content_type": "live_action", "height": 1080}
    assert pick_rate(alone + paired, parallel=2, **kw).value == pytest.approx(paired[0].rate)
    assert pick_rate(alone + paired, parallel=1, **kw).value == pytest.approx(alone[0].rate)
    # Only "alone" samples: scaled to 2 parallel encodes, not simply halved.
    two = pick_rate(alone, parallel=2, **kw).value
    assert two == pytest.approx(alone[0].rate * 2 ** -PARALLEL_ALPHA)
    assert alone[0].rate / 2 < two < alone[0].rate


def test_most_specific_level_wins():
    anim = [_s(active=600, ct="animation") for _ in range(3)]
    live = [_s(active=1800, ct="live_action") for _ in range(3)]
    r = pick_rate(anim + live, codec="X265", profile="Compact", preset="slow",
                  content_type="animation", height=1080)
    assert not r.approx and r.value == pytest.approx(anim[0].rate)


def test_falls_back_to_same_preset_then_default():
    other_profile = [_s(profile="Light") for _ in range(3)]
    r = pick_rate(other_profile, codec="X265", profile="Compact", preset="slow",
                  content_type="live_action", height=1080)
    assert not r.approx and r.value == pytest.approx(other_profile[0].rate)
    r = pick_rate([], codec="X265", profile="Compact", preset="slow",
                  content_type="live_action", height=1080)
    assert r.approx and r.samples == 0
    faster = pick_rate([], codec="X265", profile="X", preset="medium",
                       content_type="live_action", height=1080)
    assert faster.value > r.value


def test_other_preset_measured_is_scaled_and_flagged():
    r = pick_rate([_s(preset="slow")], codec="X265", profile="Archive", preset="slower",
                  content_type="live_action", height=2160)
    assert r.approx and r.value < _s().rate


def test_median_ignores_one_outlier():
    samples = [_s(active=1200), _s(active=1200), _s(active=1200), _s(active=10)]
    r = pick_rate(samples, codec="X265", profile="Compact", preset="slow",
                  content_type="live_action", height=1080)
    assert r.value == pytest.approx(_s(active=1200).rate)


def test_file_seconds():
    rate = Rate(U1080 * 0.5, approx=False, samples=3)  # 0.5x realtime
    assert file_seconds(U1080 * 600, rate) == pytest.approx(1200)


def test_live_remaining_moves_from_model_to_observed():
    assert remaining_live(1000, 0.0, 0) == 1000
    # 50 % done in 200 s of real encoding (pauses excluded): 200 s left.
    assert remaining_live(1000, 0.5, 200) == pytest.approx(200)
    early = remaining_live(1000, 0.05, 20)
    assert 380 < early < 950


def test_schedule_long_and_short_files():
    # 2 slots, one running with 100 s left; next: a 2 h film then episodes.
    run_end, wait_end = schedule([100], [7200, 1300, 1300, 1300], 2)
    assert run_end == [100]
    assert wait_end[0] == 7200                  # film starts on the free slot
    assert wait_end[1:] == [1400, 2700, 4000]   # episodes go to the other one
    assert max(wait_end) == 7200


def test_schedule_with_no_slot_used():
    _, ends = schedule([], [10, 10, 10], 1)
    assert ends == [10, 20, 30]
