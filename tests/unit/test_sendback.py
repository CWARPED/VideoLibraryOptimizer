"""Server-side send-back queue and restart recovery of validations.

- Validating a job (``request_confirm``) only marks it CONFIRMED ("validé, en
  attente de renvoi"); a single background worker replaces the originals one
  after the other, even if the browser is closed, and picks up again after a
  restart.
- A job that was VALIDATING when the app stopped has a complete output: on
  restart only the checks run again, the encode is not redone.
"""

from __future__ import annotations

import asyncio

import pytest
from test_jobs import FakeRunner, _build, _make_source, _persist_media, _wait_state

from vlo.core.enums import Codec, JobState


class CountingRunner(FakeRunner):
    def __init__(self):
        super().__init__(out_bytes=200)
        self.calls = 0

    async def run(self, args, **kw):
        self.calls += 1
        return await super().run(args, **kw)


async def _awaiting_many(tmp_path, db, n=1, runner=None):
    runner = runner or FakeRunner(out_bytes=200)
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    scan_repo.record_scan_root(str(tmp_path / "nas"), 1.0, n)
    await mgr.start()
    ids = []
    for i in range(n):
        src = _make_source(tmp_path, name=f"Film{i}.mkv")
        mf = _persist_media(scan_repo, src)
        batch = mgr.enqueue([mf], Codec.X265, "Light")
        ids.append(jobs_repo.list(batch_id=batch)[0].id)
    for jid in ids:
        await _wait_state(jobs_repo, jid, JobState.AWAITING_CONFIRMATION)
    return mgr, jobs_repo, scan_repo, ids


@pytest.mark.asyncio
async def test_confirm_marks_confirmed_then_worker_replaces(tmp_path, db):
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db, n=3)
    replaced = []

    async def on_replaced(job):
        replaced.append(job.id)

    mgr.on_replaced = on_replaced
    for jid in ids:
        job = mgr.request_confirm(jid)
        assert job.state in (JobState.CONFIRMED, JobState.COPYING_BACK)
    for jid in ids:
        await _wait_state(jobs_repo, jid, JobState.DONE)
    assert sorted(replaced) == sorted(ids)
    assert (tmp_path / "nas" / "Movies" / "Film0.mkv").stat().st_size == 200
    await mgr.stop()


@pytest.mark.asyncio
async def test_confirm_requires_awaiting(tmp_path, db):
    mgr, _jobs, _, ids = await _awaiting_many(tmp_path, db)
    mgr._sendback_hold = True  # keep it CONFIRMED for the test
    mgr.request_confirm(ids[0])
    with pytest.raises(ValueError):
        mgr.request_confirm(ids[0])
    await mgr.stop()


@pytest.mark.asyncio
async def test_unconfirm_puts_job_back(tmp_path, db):
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db)
    mgr._sendback_hold = True
    mgr.request_confirm(ids[0])
    assert jobs_repo.get(ids[0]).state is JobState.CONFIRMED
    mgr.unconfirm(ids[0])
    assert jobs_repo.get(ids[0]).state is JobState.AWAITING_CONFIRMATION
    assert (tmp_path / "nas" / "Movies" / "Film0.mkv").stat().st_size == 5000  # untouched
    await mgr.stop()


@pytest.mark.asyncio
async def test_confirmed_job_is_sent_after_restart(tmp_path, db):
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db)
    mgr._sendback_hold = True
    mgr.request_confirm(ids[0])
    await mgr.stop()
    assert jobs_repo.get(ids[0]).state is JobState.CONFIRMED

    mgr2, *_ = _build(tmp_path, db, FakeRunner())
    await mgr2.start()
    await _wait_state(jobs_repo, ids[0], JobState.DONE)
    await mgr2.stop()


@pytest.mark.asyncio
async def test_failed_send_back_returns_to_awaiting(tmp_path, db, monkeypatch):
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db)
    from vlo.jobs import pipeline

    def boom(*_a, **_k):
        raise OSError("NAS injoignable")

    monkeypatch.setattr(pipeline, "copy_verified", boom)
    mgr.request_confirm(ids[0])
    await _wait_state(jobs_repo, ids[0], JobState.AWAITING_CONFIRMATION)
    assert "NAS injoignable" in (jobs_repo.get(ids[0]).error_message or "")
    await mgr.stop()


@pytest.mark.asyncio
async def test_restart_during_validation_only_revalidates(tmp_path, db):
    runner = CountingRunner()
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db, runner=runner)
    await mgr.stop()
    calls = runner.calls
    jobs_repo.update(ids[0], state=JobState.VALIDATING, validation_json=None)  # stopped mid-check

    runner2 = CountingRunner()
    mgr2, *_ = _build(tmp_path, db, runner2)
    await mgr2.start()
    await _wait_state(jobs_repo, ids[0], JobState.AWAITING_CONFIRMATION)
    assert runner2.calls == 0 and calls > 0  # no new encode
    assert jobs_repo.get(ids[0]).validation_json
    await mgr2.stop()


@pytest.mark.asyncio
async def test_restart_during_validation_without_output_reencodes(tmp_path, db):
    mgr, jobs_repo, _, ids = await _awaiting_many(tmp_path, db)
    await mgr.stop()
    job = jobs_repo.get(ids[0])
    from pathlib import Path
    Path(job.out_path_local).unlink()
    jobs_repo.update(ids[0], state=JobState.VALIDATING)

    runner2 = CountingRunner()
    mgr2, *_ = _build(tmp_path, db, runner2)
    await mgr2.start()
    await _wait_state(jobs_repo, ids[0], JobState.AWAITING_CONFIRMATION)
    assert runner2.calls >= 1
    await mgr2.stop()
    await asyncio.sleep(0)
