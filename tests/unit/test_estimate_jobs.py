"""Encode speed measurement and queue/batch time estimates in the job manager."""

from __future__ import annotations

import asyncio

import pytest
from test_jobs import GatedRunner, _build, _make_source, _probe_for, _wait_state

from vlo.core.enums import Codec, JobState, MediaKind
from vlo.core.models import Classification, MediaFile, ScoreResult
from vlo.jobs import estimate as est
from vlo.storage.repo_settings import SettingsRepo
from vlo.storage.repo_stats import EncodeStatsRepo


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _media(scan_repo, src, *, duration=600.0, height=1080, ct="live_action"):
    p = _probe_for(str(src))
    p.duration_s, p.height, p.width, p.fps = duration, height, height * 16 // 9, 24.0
    p.raw_json = "{}"  # as a real scan: the cache only rebuilds probes that have it
    mf = MediaFile(
        id=None, path=str(src), size_bytes=src.stat().st_size, mtime=src.stat().st_mtime,
        probe=p, classification=Classification(kind=MediaKind.MOVIE, title="X", content_type=ct),
        score=ScoreResult(bpp_real=0.3, bpp_target=0.05, overhead_ratio=6.0, est_out_bytes=100,
                          est_gain_bytes=4000, score=80.0),
    )
    mf.id = scan_repo.upsert(mf, 1.0)
    return mf


@pytest.mark.asyncio
async def test_paused_time_is_not_counted_as_encoding_time(tmp_path, db, monkeypatch):
    from vlo.jobs import manager as mgr_mod
    monkeypatch.setattr(mgr_mod, "suspend_process", lambda pid: True)
    monkeypatch.setattr(mgr_mod, "resume_process", lambda pid: True)
    SettingsRepo(db).set("max_parallel_encodes", 1)
    runner = GatedRunner()
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    clock = Clock()
    mgr._mono = clock
    mf = _media(scan_repo, _make_source(tmp_path))
    await mgr.start()
    mgr.enqueue([mf], Codec.X265, "Light")
    jid = jobs_repo.list()[0].id
    await _wait_state(jobs_repo, jid, JobState.ENCODING)

    clock.t += 100           # 100 s of encoding
    mgr.pause(jid)
    clock.t += 5000          # long pause: must not count
    mgr.resume(jid)
    clock.t += 50            # 50 s more
    runner.release.set()
    await _wait_state(jobs_repo, jid, JobState.AWAITING_CONFIRMATION)

    [s] = EncodeStatsRepo(db).all()
    # The probe of the local copy (test fake) is 10 s of 1080p24.
    assert s.active_s == pytest.approx(150)
    assert s.codec == "X265" and s.profile == "Light" and s.height == 1080
    # The encode's real compression is kept too (size estimates).
    from vlo.storage.repo_compress import CompressStatsRepo
    assert CompressStatsRepo(db).all() == []    # the fake probe is not a coherent file
    out = _probe_for(mf.path)
    out.size_bytes, out.video_bitrate_bps, out.duration_s = 3_000_000, 2_000_000, 10.0
    src = _probe_for(mf.path)
    src.size_bytes, src.duration_s = 9_000_000, 10.0
    mgr._record_compression(jobs_repo.get(jid), src, out)
    [c] = CompressStatsRepo(db).all()
    assert c.crf == 20 and c.film and c.out_bpp / c.src_bpp == pytest.approx(2.5 / 8.5)
    await mgr.stop()


def _seed(db, rate_x_realtime_1080=0.5, n=3, profile="Light"):
    units = est.work_units(1920, 1080, 24, 600)
    for _ in range(n):
        EncodeStatsRepo(db).add(est.Sample("X265", profile, "slow", "live_action", 1080,
                                           units, 600 / rate_x_realtime_1080, 1.0), 1.0)


@pytest.mark.asyncio
async def test_selection_estimate_depends_on_each_source(tmp_path, db):
    SettingsRepo(db).set("max_parallel_encodes", 1)
    _seed(db)  # machine: 0.5x realtime at 1080p
    mgr, _jobs, scan_repo = _build(tmp_path, db, GatedRunner())
    ep = _media(scan_repo, _make_source(tmp_path, name="ep.mkv"), duration=1320)
    film4k = _media(scan_repo, _make_source(tmp_path, name="f.mkv"), duration=7200, height=2160)
    r = mgr.estimate_selection([ep, film4k], Codec.X265, "Light")
    by_id = {f["id"]: f["s"] for f in r["files"]}
    assert by_id[ep.id] == pytest.approx(2640, rel=0.01)       # 22 min at 0.5x
    assert by_id[film4k.id] > 10 * by_id[ep.id]                 # 4x pixels, 5.5x longer
    assert r["lot_s"] == pytest.approx(sum(by_id.values()), rel=0.01)  # one slot
    assert not r["approx"] and r["finish_in_s"] == r["lot_s"]   # empty queue

    SettingsRepo(db).set("max_parallel_encodes", 2)
    r2 = mgr.estimate_selection([ep, film4k], Codec.X265, "Light")
    # Two slots: both files run together, each a bit slower (measured alone,
    # scaled), and the lot ends with the longest one.
    slow = 2 ** est.PARALLEL_ALPHA
    assert r2["lot_s"] == pytest.approx(slow * by_id[film4k.id], rel=0.01)


@pytest.mark.asyncio
async def test_unknown_machine_is_flagged_approx(tmp_path, db):
    mgr, _jobs, scan_repo = _build(tmp_path, db, GatedRunner())
    mf = _media(scan_repo, _make_source(tmp_path))
    r = mgr.estimate_selection([mf], Codec.SVTAV1, "Light")
    assert r["approx"] and r["lot_s"] > 0


@pytest.mark.asyncio
async def test_queue_estimate_schedules_running_and_waiting(tmp_path, db):
    SettingsRepo(db).set("max_parallel_encodes", 1)
    _seed(db)
    runner = GatedRunner()
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    a = _media(scan_repo, _make_source(tmp_path, name="a.mkv"), duration=600)
    b = _media(scan_repo, _make_source(tmp_path, name="b.mkv"), duration=1200)
    await mgr.start()
    mgr.enqueue([a, b], Codec.X265, "Light")
    ja, jb = sorted(j.id for j in jobs_repo.list())
    await _wait_state(jobs_repo, ja, JobState.ENCODING)
    await asyncio.sleep(0.05)
    q = mgr.queue_estimate()
    # The running file is modelled from its local probe (10 s fake): tiny.
    assert q["jobs"][jb]["remaining_s"] == pytest.approx(2400, rel=0.01)
    assert q["finish_in_s"] == q["jobs"][jb]["end_in_s"]
    assert q["jobs"][jb]["end_in_s"] >= q["jobs"][ja]["end_in_s"] + 2400 - 1
    assert not q["held"]
    mgr.stop_after_current()
    assert mgr.queue_estimate()["held"]
    runner.release.set()
    await mgr.stop()
