"""Manual queue: adding files never starts an encode; the user starts the
queue, and it stops by itself once empty."""

from __future__ import annotations

import asyncio

import pytest
from test_jobs import FakeRunner, _make_source, _persist_media, _wait_state

from vlo.config import Settings
from vlo.core.enums import Codec, JobState
from vlo.jobs.manager import JobManager
from vlo.storage.repo_jobs import JobsRepo
from vlo.storage.repo_scan import ScanRepo
from vlo.storage.repo_settings import SettingsRepo
from vlo.ws.broadcaster import Broadcaster


def _mgr(tmp_path, db):
    import test_jobs
    settings = Settings(db_path=tmp_path / "x.db", work_dir=tmp_path / "work",
                        disk_space_margin_bytes=0)  # queue_manual_start defaults to True
    jobs, scan = JobsRepo(db), ScanRepo(db)
    mgr = JobManager(
        settings=settings, jobs_repo=jobs, scan_repo=scan, settings_repo=SettingsRepo(db),
        broadcaster=Broadcaster(), probe_path=lambda p: test_jobs._probe_for(p),
        runner=FakeRunner(), decode_check=test_jobs._decode_ok,
        audio_end_check=test_jobs._audio_end_full, now_fn=lambda: 1234.0,
    )
    return mgr, jobs, scan


@pytest.mark.asyncio
async def test_adding_files_does_not_start_until_launched(tmp_path, db):
    mgr, jobs, scan = _mgr(tmp_path, db)
    await mgr.start()
    assert mgr.is_stopped()
    mf = _persist_media(scan, _make_source(tmp_path))
    mgr.enqueue([mf], Codec.X265, "Light")
    await asyncio.sleep(0.2)
    jid = jobs.list()[0].id
    assert jobs.get(jid).state is JobState.QUEUED

    mgr.resume_all()  # "Lancer la file"
    await _wait_state(jobs, jid, JobState.AWAITING_CONFIRMATION)
    await asyncio.sleep(0.1)
    assert mgr.is_stopped()  # drained: stopped again

    mf2 = _persist_media(scan, _make_source(tmp_path, name="B.mkv"))
    mgr.enqueue([mf2], Codec.X265, "Light")
    await asyncio.sleep(0.2)
    assert max(jobs.list(), key=lambda j: j.id).state is JobState.QUEUED
    await mgr.stop()


@pytest.mark.asyncio
async def test_pause_survives_restart_as_stopped(tmp_path, db):
    mgr, *_ = _mgr(tmp_path, db)
    await mgr.start()
    mgr.resume_all()
    mgr.pause_all()
    await mgr.stop()
    mgr2, *_ = _mgr(tmp_path, db)
    await mgr2.start()
    assert mgr2.is_stopped() and not mgr2.is_paused()
    await mgr2.stop()
