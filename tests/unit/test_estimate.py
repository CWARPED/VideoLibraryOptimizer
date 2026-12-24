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


# --- source bitrate -----------------------------------------------------------
def _sb(bpp, fps1080, **kw):
    """A sample encoded at ``fps1080`` (1080p frames per second) from a source of ``bpp``."""
    s = _s(units_s=600, active=600 * 24.0 / fps1080, **kw)
    s.bpp = bpp
    return s


KW = {"codec": "X265", "profile": "Compact", "preset": "slow", "height": 1080}


def test_source_bpp():
    from vlo.jobs.estimate import source_bpp
    # 18 GB, 1080p24, 1 h 40: a Blu-ray remux.
    assert source_bpp(18_000_000_000, 1920, 1080, 24, 6000) == pytest.approx(0.482, abs=0.001)
    assert source_bpp(0, 1920, 1080, 24, 6000) == 0
    assert source_bpp(18_000_000_000, 0, 1080, 24, 6000) == 0
    assert source_bpp(18_000_000_000, 1920, 1080, 24, 0) == 0


def test_a_heavy_remux_is_estimated_slower_than_the_episodes_it_was_measured_on():
    """The real case: 24 episodes at 0.17 bpp encoded at 45 fps, then films at
    0.5-0.65 bpp that ran at 20-26 fps while the estimate said 45."""
    from vlo.jobs.estimate import BPP_BETA_DEFAULT
    episodes = [_sb(0.173, 45, ct="animation") for _ in range(24)]
    r = pick_rate(episodes, content_type="live_action", bpp=0.52, **KW)
    assert r.value == pytest.approx(episodes[0].rate * (0.52 / 0.173) ** BPP_BETA_DEFAULT)
    fps = r.value / U1080 * 24
    assert 20 < fps < 30                     # was 45 before: twice too optimistic
    # Same bitrate as the samples: nothing changes.
    same = pick_rate(episodes, content_type="animation", bpp=0.173, **KW)
    assert same.value == pytest.approx(episodes[0].rate)
    # No bitrate known for the file: the plain median, as before.
    assert pick_rate(episodes, content_type="animation", **KW).value == \
        pytest.approx(episodes[0].rate)


def test_exponent_is_learnt_from_this_machine_once_bitrates_differ():
    from vlo.jobs.estimate import BPP_BETA_DEFAULT, fit_bpp_beta
    episodes = [_sb(0.173, 45, ct="animation") for _ in range(5)]
    assert fit_bpp_beta(episodes) == BPP_BETA_DEFAULT          # one bitrate only
    true_beta = -0.7
    films = [_sb(b, 45 * (b / 0.173) ** true_beta) for b in (0.45, 0.52, 0.65)]
    assert fit_bpp_beta(episodes + films) == pytest.approx(true_beta, abs=0.01)
    # A crazy measurement cannot push the exponent out of its range.
    wild = [_sb(b, 45 * (b / 0.173) ** -3) for b in (0.45, 0.52, 0.65)]
    assert fit_bpp_beta(episodes + wild) == -0.9
    # A faster profile is not mistaken for an effect of the bitrate.
    light = [_sb(0.6, 90, profile="Light") for _ in range(6)]
    assert fit_bpp_beta(episodes + light) == BPP_BETA_DEFAULT


def test_scaling_is_bounded_and_old_samples_without_bitrate_still_count():
    from vlo.jobs.estimate import BPP_BETA_DEFAULT
    episodes = [_sb(0.1, 40) for _ in range(3)]
    far = pick_rate(episodes, content_type="live_action", bpp=5.0, **KW)
    assert far.value == pytest.approx(episodes[0].rate * 6 ** BPP_BETA_DEFAULT)
    legacy = [_s() for _ in range(3)]                             # bpp unknown
    assert pick_rate(legacy, content_type="live_action", bpp=0.5, **KW).value == \
        pytest.approx(legacy[0].rate)


def test_a_lighter_source_than_any_measured_is_not_assumed_faster():
    episodes = [_sb(0.173, 45, ct="animation") for _ in range(4)]
    light = pick_rate(episodes, content_type="animation", bpp=0.05, **KW)
    assert light.value == pytest.approx(episodes[0].rate)
    # Between two measured bitrates the speed is interpolated both ways.
    mixed = [*episodes, *[_sb(0.6, 22) for _ in range(4)]]
    mid = pick_rate(mixed, content_type="live_action", bpp=0.3, **KW)
    assert _sb(0.6, 22).rate < mid.value < episodes[0].rate
