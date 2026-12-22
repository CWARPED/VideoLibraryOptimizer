"""Time window, "PC in use" detection and their effect on the queue."""

from __future__ import annotations

import asyncio

import pytest
from test_jobs import (
    FakeRunner,
    GatedRunner,
    _build,
    _make_source,
    _persist_media,
    _wait_state,
)

import vlo.jobs.manager as mgr_mod
from vlo.core.enums import Codec, JobState
from vlo.jobs import automation as auto
from vlo.jobs.automation import AutoConfig, BusyDetector, hold_reason, in_window, parse_hm


# --- pure rules -----------------------------------------------------------
def test_parse_hm():
    assert parse_hm("23:05") == 23 * 60 + 5
    assert parse_hm("7:00") == 420
    for bad in ("24:00", "12:60", "noon", "", "12"):
        with pytest.raises(ValueError):
            parse_hm(bad)


def test_window_same_day_and_across_midnight():
    assert in_window(parse_hm("10:00"), parse_hm("09:00"), parse_hm("17:00"))
    assert not in_window(parse_hm("17:00"), parse_hm("09:00"), parse_hm("17:00"))  # end excluded
    night = (parse_hm("23:00"), parse_hm("07:00"))
    assert in_window(parse_hm("23:00"), *night)
    assert in_window(parse_hm("03:30"), *night)
    assert not in_window(parse_hm("07:00"), *night)
    assert not in_window(parse_hm("15:00"), *night)
    assert in_window(parse_hm("15:00"), 60, 60)  # start == end: the whole day


def test_hold_reason_schedule_wins_over_busy():
    cfg = AutoConfig(schedule_enabled=True, schedule_start="23:00", schedule_end="07:00",
                     pause_when_busy=True)
    assert hold_reason(cfg, parse_hm("15:00"), busy=True) == auto.HOLD_SCHEDULE
    assert hold_reason(cfg, parse_hm("02:00"), busy=True) == auto.HOLD_BUSY
    assert hold_reason(cfg, parse_hm("02:00"), busy=False) is None
    assert hold_reason(AutoConfig(), parse_hm("15:00"), busy=True) is None  # everything off


def test_malformed_schedule_never_blocks():
    cfg = AutoConfig(schedule_enabled=True, schedule_start="oops", schedule_end="07:00")
    assert hold_reason(cfg, 600, busy=False) is None


def test_busy_detector_needs_sustained_load_and_sustained_calm():
    d = BusyDetector(enter_s=20, leave_s=180)
    assert d.update(50, None, 0) is False       # a burst is not enough
    assert d.update(50, None, 10) is False
    assert d.update(2, None, 15) is False       # it stopped: the clock restarts
    assert d.update(50, None, 20) is False
    assert d.update(50, None, 40) is True       # 20 s of load
    assert d.update(1, None, 50) is True        # calm, but not for long enough
    assert d.update(12, None, 100) is True      # between the two thresholds: still in use
    assert d.update(1, None, 110) is True
    assert d.update(1, None, 289) is True
    assert d.update(1, None, 290) is False      # 180 s of calm


def test_busy_detector_gpu_and_sensitivity():
    d = BusyDetector(enter_s=0, leave_s=0)
    assert d.update(1, 90, 0) is True           # a game: little CPU, busy GPU
    d.reset()
    assert d.update(10, None, 0, "normal") is False
    assert d.update(10, None, 0, "high") is True
    d.reset()
    assert d.update(20, None, 0, "low") is False


# --- effect on the queue ----------------------------------------------------
def _patch_suspend(monkeypatch):
    calls = []
    monkeypatch.setattr(mgr_mod, "suspend_process", lambda pid: calls.append("suspend") or True)
    monkeypatch.setattr(mgr_mod, "resume_process", lambda pid: calls.append("resume") or True)
    return calls


async def _settle():
    for _ in range(10):
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_outside_window_nothing_starts_then_starts_in_window(tmp_path, db):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner())
    mgr._cfg_repo.set("schedule_enabled", True)
    mgr._cfg_repo.set("schedule_start", "23:00")
    mgr._cfg_repo.set("schedule_end", "07:00")
    now = {"m": parse_hm("15:00")}
    mgr.clock_minutes = lambda: now["m"]
    mgr.auto_interval_s = 3600  # ticks are driven by hand
    media = _persist_media(scan_repo, _make_source(tmp_path))

    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    await _settle()
    job = jobs_repo.list()[0]
    assert job.state is JobState.QUEUED
    assert mgr.auto_status() == {"hold": "schedule", "override": False, "resume_at": "23:00"}
    assert mgr.queue_estimate()["held"] is True

    now["m"] = parse_hm("23:00")
    mgr.automation_tick()
    await _wait_state(jobs_repo, job.id, JobState.AWAITING_CONFIRMATION)
    assert mgr.auto_status()["hold"] is None
    await mgr.stop()


@pytest.mark.asyncio
async def test_busy_freezes_running_encode_and_resumes_it(tmp_path, db, monkeypatch):
    calls = _patch_suspend(monkeypatch)
    runner = GatedRunner()
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    mgr._cfg_repo.set("pause_when_busy", True)
    mgr._busy = BusyDetector(enter_s=0, leave_s=0)
    mgr.auto_interval_s = 3600
    media = [_persist_media(scan_repo, _make_source(tmp_path, name=f"F{i}.mkv")) for i in range(3)]

    await mgr.start()
    mgr.enqueue(media, Codec.X265, "Light")
    for _ in range(250):
        if len(jobs_repo.list(state=JobState.ENCODING)) == 2:
            break
        await asyncio.sleep(0.02)

    mgr.automation_tick((80.0, None))  # the PC is in use
    assert len(jobs_repo.list(state=JobState.PAUSED)) == 2
    assert calls.count("suspend") == 2
    assert mgr.auto_status()["hold"] == "busy"

    mgr.automation_tick((1.0, None))   # calm again
    assert len(jobs_repo.list(state=JobState.ENCODING)) == 2
    assert calls.count("resume") == 2
    assert mgr.auto_status()["hold"] is None
    runner.release.set()
    await mgr.stop()


@pytest.mark.asyncio
async def test_job_paused_by_the_user_is_not_resumed_by_the_automation(tmp_path, db, monkeypatch):
    _patch_suspend(monkeypatch)
    runner = GatedRunner()
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    mgr._cfg_repo.set("pause_when_busy", True)
    mgr._busy = BusyDetector(enter_s=0, leave_s=0)
    mgr.auto_interval_s = 3600
    media = [_persist_media(scan_repo, _make_source(tmp_path, name=f"F{i}.mkv")) for i in range(2)]
    await mgr.start()
    mgr.enqueue(media, Codec.X265, "Light")
    for _ in range(250):
        if len(jobs_repo.list(state=JobState.ENCODING)) == 2:
            break
        await asyncio.sleep(0.02)
    mine = jobs_repo.list(state=JobState.ENCODING)[0]
    mgr.pause(mine.id)

    mgr.automation_tick((80.0, None))
    mgr.automation_tick((1.0, None))
    assert jobs_repo.get(mine.id).state is JobState.PAUSED
    assert len(jobs_repo.list(state=JobState.ENCODING)) == 1
    runner.release.set()
    await mgr.stop()


@pytest.mark.asyncio
async def test_run_now_overrides_the_window_until_the_queue_stops(tmp_path, db):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner())
    mgr._cfg_repo.set("schedule_enabled", True)
    mgr.clock_minutes = lambda: parse_hm("15:00")
    mgr.auto_interval_s = 3600
    media = _persist_media(scan_repo, _make_source(tmp_path))
    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    await _settle()
    job = jobs_repo.list()[0]
    assert job.state is JobState.QUEUED

    mgr.run_now()
    mgr.automation_tick()  # the rule still says "wait": the override holds
    await _wait_state(jobs_repo, job.id, JobState.AWAITING_CONFIRMATION)
    assert mgr.auto_status() == {"hold": None, "override": True, "resume_at": "23:00"}

    mgr.stop_after_current()  # the queue stops: back to the rules
    assert mgr.auto_status()["hold"] == "schedule"
    assert mgr.auto_status()["override"] is False
    await mgr.stop()


@pytest.mark.asyncio
async def test_resume_all_while_held_keeps_encodes_frozen(tmp_path, db, monkeypatch):
    calls = _patch_suspend(monkeypatch)
    runner = GatedRunner()
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    mgr._cfg_repo.set("pause_when_busy", True)
    mgr._busy = BusyDetector(enter_s=0, leave_s=0)
    mgr.auto_interval_s = 3600
    media = _persist_media(scan_repo, _make_source(tmp_path))
    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    job = None
    for _ in range(250):
        enc = jobs_repo.list(state=JobState.ENCODING)
        if enc:
            job = enc[0]
            break
        await asyncio.sleep(0.02)
    mgr.pause_all()
    mgr.automation_tick((80.0, None))
    mgr.resume_all()  # "Lancer" while the PC is in use
    assert jobs_repo.get(job.id).state is JobState.PAUSED
    assert "resume" not in calls
    mgr.automation_tick((1.0, None))
    assert jobs_repo.get(job.id).state is JobState.ENCODING
    runner.release.set()
    await mgr.stop()


# --- automatic confirmation ---------------------------------------------------
@pytest.mark.asyncio
async def test_auto_confirm_replaces_without_the_user(tmp_path, db):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner())
    mgr._cfg_repo.set("auto_confirm", True)
    src = _make_source(tmp_path)
    media = _persist_media(scan_repo, src)
    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    job = jobs_repo.list()[0]
    done = await _wait_state(jobs_repo, job.id, JobState.DONE)
    assert src.stat().st_size == 200            # the encode replaced the original
    assert done.id in mgr.restorable_job_ids()  # which can still be restored
    await mgr.stop()


@pytest.mark.asyncio
async def test_auto_confirm_is_off_without_a_trash(tmp_path, db):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner())
    mgr._cfg_repo.set("auto_confirm", True)
    mgr._cfg_repo.set("trash_days", 0)
    media = _persist_media(scan_repo, _make_source(tmp_path))
    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    job = jobs_repo.list()[0]
    await _wait_state(jobs_repo, job.id, JobState.AWAITING_CONFIRMATION)
    await _settle()
    assert jobs_repo.get(job.id).state is JobState.AWAITING_CONFIRMATION
    await mgr.stop()


# --- events for the notifications -----------------------------------------------
@pytest.mark.asyncio
async def test_queue_done_event_once_with_summary(tmp_path, db):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner())
    events = []
    mgr.on_event = lambda name, d: events.append((name, d))
    media = [_persist_media(scan_repo, _make_source(tmp_path, name=f"F{i}.mkv")) for i in range(2)]
    await mgr.start()
    mgr.enqueue(media, Codec.X265, "Light")
    for j in jobs_repo.list():
        await _wait_state(jobs_repo, j.id, JobState.AWAITING_CONFIRMATION)
    await _settle()
    assert events == [("queue_done", {"ok": 2, "failed": 0, "gain": 2 * (5000 - 200),
                                      "awaiting": 2, "auto_confirm": False})]
    await mgr.stop()


@pytest.mark.asyncio
async def test_failed_job_event(tmp_path, db):
    async def decode_bad(_bin, _path):
        return False

    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner(), decode=decode_bad)
    events = []
    mgr.on_event = lambda name, d: events.append((name, d))
    media = _persist_media(scan_repo, _make_source(tmp_path))
    await mgr.start()
    mgr.enqueue([media], Codec.X265, "Light")
    job = jobs_repo.list()[0]
    for _ in range(250):
        if jobs_repo.get(job.id).state is JobState.FAILED:
            break
        await asyncio.sleep(0.02)
    await _settle()
    names = [n for n, _ in events]
    assert names == ["job_failed", "queue_done"]
    assert events[0][1]["name"] == "Film.mkv"
    assert events[1][1]["failed"] == 1 and events[1][1]["ok"] == 0
    await mgr.stop()
