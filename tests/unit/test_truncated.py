"""Sources cut short (interrupted downloads): found at scan time, never encoded.

A truncated file keeps announcing its full duration in its header; only its
last packets tell where the video really stops (Last Exile S01E19: 24:22
announced, video ends at 10:52). Encoding it wasted ~15 min per file before
the duration check refused the output.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess

import pytest
from test_jobs import FakeRunner, _build, _make_source, _persist_media, _probe_for

from vlo.api.schemas import exclusion_category
from vlo.core.enums import Codec, JobState, MediaKind
from vlo.core.models import Classification, ProbeResult
from vlo.probe.service import ProbeService
from vlo.scoring.score import ScoringConfig, compute_score

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not installed")


def _probe(duration: float, end: float | None) -> ProbeResult:
    return ProbeResult(path="s.mkv", size_bytes=700_000_000, duration_s=duration, width=1920,
                       height=1080, fps=23.976, vcodec="h264", pix_fmt="yuv420p", is_hdr=False,
                       is_dolby_vision=False, video_bitrate_bps=3_800_000,
                       overall_bitrate_bps=3_840_000, content_end_s=end)


def test_truncated_only_when_the_video_stops_well_before_the_announced_end():
    assert _probe(1462.8, 652.2).is_truncated               # Last Exile S01E19
    assert not _probe(1462.8, 1462.7).is_truncated          # cut in the last frames
    assert not _probe(1462.8, 1455.0).is_truncated          # 8 s short: under 10 s
    assert not _probe(3600.0, 3570.0).is_truncated          # 30 s of 1 h: under 1 %
    assert not _probe(1462.8, None).is_truncated            # never looked at
    assert not _probe(1462.8, -1.0).is_truncated            # complete or unknown


def test_a_truncated_source_is_excluded_with_its_own_category():
    cls = Classification(kind=MediaKind.EPISODE, series_slug="last-exile", season=1, episode=19)
    score = compute_score(_probe(1462.8, 652.2), cls, ScoringConfig())
    assert score.excluded_reason == "incomplete source: video ends at 652 s of 1463 s"
    assert exclusion_category(score.excluded_reason) == "incomplete"
    assert compute_score(_probe(1462.8, 1462.7), cls, ScoringConfig()).excluded_reason is None


@needs_ffmpeg
def test_probe_measures_where_a_cut_file_really_ends(tmp_path):
    full = tmp_path / "full.mkv"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=120",
                    "-f", "lavfi", "-i", "sine=d=120", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "50", "-c:a", "aac", "-shortest", str(full)], check=True)
    cut = tmp_path / "cut.mkv"
    data = full.read_bytes()
    cut.write_bytes(data[: len(data) * 2 // 5])      # interrupted download

    svc = ProbeService(FFPROBE)
    p_full, p_cut = svc.probe(str(full)), svc.probe(str(cut))
    assert p_full.content_end_s == -1.0 and not p_full.is_truncated
    # Same announced duration, but the video stops around 48 s.
    assert abs(p_cut.duration_s - 120) < 1.5
    assert 30 < p_cut.content_end_s < 70 and p_cut.is_truncated


@needs_ffmpeg
def test_a_video_ending_before_longer_audio_is_not_cut_short(tmp_path):
    # Seen on the library (SAKAMOTO DAYS, Beef): the header duration follows a
    # longer audio or subtitle stream. The file is whole: never excluded.
    f = tmp_path / "long-audio.mkv"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=40",
                    "-f", "lavfi", "-i", "sine=d=100", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", str(f)], check=True)
    p = ProbeService(FFPROBE).probe(str(f))
    assert p.duration_s > 90 and p.content_end_s == -1.0 and not p.is_truncated


def test_rows_scanned_before_the_check_are_not_probed_again(tmp_path, db):
    # Re-checking the whole library would add ~30 min to the next scan
    # (0.7 s a file on the NAS): old rows are checked by « Tout ré-analyser »
    # or right before their encode.
    from vlo.storage.repo_scan import ScanRepo
    repo = ScanRepo(db)
    src = _make_source(tmp_path)
    mf = _persist_media(repo, src)
    mf.probe.raw_json = "{}"
    repo.upsert(mf, 1.0)
    st = src.stat()
    assert repo.get_by_id(mf.id).probe.content_end_s is None
    assert repo.cache_is_fresh(str(src), st.st_size, st.st_mtime)
    mf.probe.content_end_s = 652.2
    repo.upsert(mf, 1.0)
    assert repo.get_by_id(mf.id).probe.content_end_s == 652.2


@pytest.mark.asyncio
async def test_a_truncated_source_fails_before_encoding(tmp_path, db):
    src = _make_source(tmp_path)
    runner = FakeRunner()
    calls = []

    async def run(args, **kw):
        calls.append(args)
        return await FakeRunner.run(runner, args, **kw)

    runner.run = run
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)

    def probe_path(path):
        p = _probe_for(path)
        p.duration_s, p.content_end_s = 1462.8, 652.2
        return p

    mgr._probe_path = probe_path
    refreshed = []

    async def on_incomplete(file_id):
        refreshed.append(file_id)

    mgr.on_source_incomplete = on_incomplete
    mf = _persist_media(scan_repo, src)
    await mgr.start()
    job_id = jobs_repo.list(batch_id=mgr.enqueue([mf], Codec.X265, "Light"))[0].id
    for _ in range(250):
        if jobs_repo.get(job_id).state is JobState.FAILED:
            break
        await asyncio.sleep(0.02)
    job = jobs_repo.get(job_id)
    assert job.state is JobState.FAILED
    assert job.error_message.endswith("incomplete source: video ends at 652.2s of 1462.8s")
    assert calls == []                      # ffmpeg never started
    assert refreshed == [mf.id]             # the library row is looked at again
    assert src.stat().st_size == 5000 and os.path.exists(src)
    await mgr.stop()
