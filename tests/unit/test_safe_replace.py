"""Replacement safety: trash + undo, changed-source guard, verified copy,
crash recovery, trash purge."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from test_jobs import FakeRunner, _build, _make_source, _persist_media, _wait_state

from vlo.config import TRASH_DIRNAME
from vlo.core.enums import Codec, JobState
from vlo.jobs import pipeline
from vlo.storage import repo_trash
from vlo.storage.repo_settings import SettingsRepo
from vlo.storage.repo_trash import TrashRepo


async def _awaiting(tmp_path, db, *, name="Film.mkv", root=True):
    src = _make_source(tmp_path, name=name)
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, FakeRunner(out_bytes=200))
    if root:
        scan_repo.record_scan_root(str(src.parent.parent), 1.0, 1)  # library = tmp/nas
    mf = _persist_media(scan_repo, src)
    await mgr.start()
    batch = mgr.enqueue([mf], Codec.X265, "Light")
    job_id = jobs_repo.list(batch_id=batch)[0].id
    await _wait_state(jobs_repo, job_id, JobState.AWAITING_CONFIRMATION)
    return src, mgr, jobs_repo, scan_repo, mf, job_id


@pytest.mark.asyncio
async def test_original_goes_to_library_trash_and_can_be_restored(tmp_path, db):
    src, mgr, jobs_repo, scan_repo, mf, job_id = await _awaiting(tmp_path, db)
    original_bytes = src.read_bytes()

    await mgr.confirm(job_id)
    assert src.stat().st_size == 200  # replaced
    trashed = list((tmp_path / "nas" / TRASH_DIRNAME).rglob("Film.mkv"))
    assert len(trashed) == 1 and trashed[0].read_bytes() == original_bytes
    assert trashed[0].parent.name == "Movies"  # relative path mirrored
    assert mgr.trash_summary()["count"] == 1
    assert job_id in mgr.restorable_job_ids()
    assert SettingsRepo(db).get("total_encodes_done") == 1

    await mgr.restore(job_id)
    assert src.read_bytes() == original_bytes
    assert jobs_repo.get(job_id).state is JobState.RESTORED
    assert not (tmp_path / "nas" / TRASH_DIRNAME).exists()  # empty trash dirs pruned
    assert scan_repo.get_by_id(mf.id).size_bytes == len(original_bytes)
    assert scan_repo.get_by_id(mf.id).reencoded_at is None
    assert SettingsRepo(db).get("total_encodes_done") == 0
    await mgr.stop()


@pytest.mark.asyncio
async def test_restore_renamed_output_puts_original_name_back(tmp_path, db):
    src, mgr, *_rest, job_id = await _awaiting(tmp_path, db, name="Film.mp4")
    await mgr.confirm(job_id)
    assert src.with_suffix(".mkv").exists() and not src.exists()
    await mgr.restore(job_id)
    assert src.exists() and not src.with_suffix(".mkv").exists()
    await mgr.stop()


@pytest.mark.asyncio
async def test_trash_next_to_file_without_known_root(tmp_path, db):
    src, mgr, *_rest, job_id = await _awaiting(tmp_path, db, root=False)
    await mgr.confirm(job_id)
    assert list((src.parent / TRASH_DIRNAME).rglob("Film.mkv"))
    await mgr.stop()


@pytest.mark.asyncio
async def test_trash_disabled_deletes_original(tmp_path, db):
    src, mgr, *_rest, job_id = await _awaiting(tmp_path, db)
    SettingsRepo(db).set("trash_days", 0)
    await mgr.confirm(job_id)
    assert src.stat().st_size == 200
    assert not (tmp_path / "nas" / TRASH_DIRNAME).exists()
    await mgr.stop()


@pytest.mark.asyncio
async def test_changed_source_is_never_overwritten(tmp_path, db):
    src, mgr, jobs_repo, *_rest, job_id = await _awaiting(tmp_path, db)
    src.write_bytes(b"N" * 7000)  # Radarr dropped a better release meanwhile

    with pytest.raises(pipeline.SourceChangedError):
        await mgr.confirm(job_id)
    assert src.read_bytes() == b"N" * 7000
    job = jobs_repo.get(job_id)
    assert job.state is JobState.FAILED and "modifié" in job.error_message
    assert not list(src.parent.glob("*.vlo-tmp*"))
    assert not (tmp_path / "nas" / TRASH_DIRNAME).exists()
    await mgr.stop()


@pytest.mark.asyncio
async def test_corrupted_copy_back_leaves_library_untouched(tmp_path, db, monkeypatch):
    src, mgr, jobs_repo, *_rest, job_id = await _awaiting(tmp_path, db)
    original = src.read_bytes()
    monkeypatch.setattr(pipeline, "_hash_file", lambda *_a, **_k: "bad")

    with pytest.raises(pipeline.IntegrityError):
        await mgr.confirm(job_id)
    assert src.read_bytes() == original
    job = jobs_repo.get(job_id)
    assert job.state is JobState.AWAITING_CONFIRMATION  # can simply retry
    assert "rien n'a été modifié" in job.error_message
    assert not list(src.parent.glob("*.vlo-tmp*"))

    monkeypatch.undo()
    await mgr.confirm(job_id)  # retry works
    assert jobs_repo.get(job_id).state is JobState.DONE
    await mgr.stop()


def test_copy_verified_flushes_every_chunk(tmp_path, monkeypatch):
    """Data left pending on a network share blocks every ffmpeg launch until
    it is sent (see oscompat.files.flush_chunk): no chunk may stay unflushed."""
    monkeypatch.setattr(pipeline, "_COPY_CHUNK", 1000)
    flushed = []
    monkeypatch.setattr(pipeline, "flush_chunk", lambda fd: flushed.append(os.fstat(fd).st_size))
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(os.urandom(3500))
    pipeline.copy_verified(a, b)
    assert flushed == [1000, 2000, 3000, 3500]
    assert b.read_bytes() == a.read_bytes()


def test_copy_verified_roundtrip(tmp_path):
    a = tmp_path / "a.bin"
    a.write_bytes(bytes(range(256)) * 5000)
    b = tmp_path / "b.bin"
    digest = pipeline.copy_verified(a, b)
    assert b.read_bytes() == a.read_bytes() and len(digest) == 64


@pytest.mark.asyncio
async def test_crash_mid_swap_is_rolled_back_at_startup(tmp_path, db):
    src, mgr, jobs_repo, *_rest, job_id = await _awaiting(tmp_path, db)
    await mgr.stop()
    original = src.read_bytes()
    # Simulate a stop right after "original moved to trash", before the rename.
    job = jobs_repo.get(job_id)
    tmp = src.with_name("Film.vlo-tmp.mkv")
    pipeline.copy_verified(Path(job.out_path_local), tmp)
    trash = tmp_path / "nas" / TRASH_DIRNAME / "x" / "Movies" / "Film.mkv"
    TrashRepo(db).add_pending(job_id=job_id, media_file_id=job.media_file_id,
                              original_path=str(src), trash_path=str(trash),
                              final_path=str(src), size_bytes=len(original), now=1.0)
    pipeline.move(src, trash)
    jobs_repo.update(job_id, state=JobState.REPLACING)

    mgr2, *_ = _build(tmp_path, db, FakeRunner())
    mgr2._sendback_hold = True  # look at the rolled-back state before the retry
    await mgr2.start()
    assert src.read_bytes() == original
    assert not tmp.exists() and not trash.exists()
    # Already validated by the user: queued again for the send-back worker.
    assert jobs_repo.get(job_id).state is JobState.CONFIRMED
    assert TrashRepo(db).latest_for_job(job_id) is None
    mgr2._sendback_hold = False
    mgr2._sendback_wake.set()
    await _wait_state(jobs_repo, job_id, JobState.DONE)
    assert src.stat().st_size == 200
    await mgr2.stop()


@pytest.mark.asyncio
async def test_crash_after_swap_is_completed_at_startup(tmp_path, db):
    src, mgr, jobs_repo, *_rest, job_id = await _awaiting(tmp_path, db)
    await mgr.stop()
    job = jobs_repo.get(job_id)
    trash = tmp_path / "nas" / TRASH_DIRNAME / "x" / "Movies" / "Film.mkv"
    entry = TrashRepo(db).add_pending(job_id=job_id, media_file_id=job.media_file_id,
                                      original_path=str(src), trash_path=str(trash),
                                      final_path=str(src), size_bytes=5000, now=1.0)
    pipeline.move(src, trash)
    pipeline.copy_verified(Path(job.out_path_local), src)  # rename already happened
    jobs_repo.update(job_id, state=JobState.REPLACING)

    mgr2, *_ = _build(tmp_path, db, FakeRunner())
    await mgr2.start()
    assert jobs_repo.get(job_id).state is JobState.DONE
    assert TrashRepo(db).get(entry).status == repo_trash.DONE
    assert src.stat().st_size == 200 and trash.exists()
    await mgr2.stop()


@pytest.mark.asyncio
async def test_old_trash_is_purged(tmp_path, db):
    _src, mgr, *_rest, job_id = await _awaiting(tmp_path, db)
    await mgr.confirm(job_id)
    SettingsRepo(db).set("trash_days", 1)
    assert await mgr.purge_trash() == (0, 0)  # too recent (now_fn is frozen)
    mgr._now = lambda: 1234.0 + 2 * 86400
    n, freed = await mgr.purge_trash()
    assert n == 1 and freed == 5000
    assert not (tmp_path / "nas" / TRASH_DIRNAME).exists()
    with pytest.raises(ValueError):
        await mgr.restore(job_id)
    await mgr.stop()


@pytest.mark.asyncio
async def test_scanner_ignores_trash_and_temp_files(tmp_path):
    from vlo.scan.scanner import iter_video_files

    lib = tmp_path / "lib"
    (lib / TRASH_DIRNAME / "x").mkdir(parents=True)
    (lib / TRASH_DIRNAME / "x" / "Old.mkv").write_bytes(b"x")
    (lib / "A.vlo-tmp.mkv").write_bytes(b"x")
    (lib / "A.mkv").write_bytes(b"x")
    names = [Path(e.path).name for e in iter_video_files(str(lib))]
    assert names == ["A.mkv"]
    await asyncio.sleep(0)
