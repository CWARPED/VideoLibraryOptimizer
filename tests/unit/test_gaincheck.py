"""Early gain check: an encode that would save too little stops a few minutes in."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
from test_jobs import FakeRunner, _build, _make_source, _persist_media

from vlo.core.enums import Codec, JobState
from vlo.encode.runner import EncodeProgress, EncodeResult
from vlo.jobs import gaincheck
from vlo.storage.repo_compress import CompressStatsRepo

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")


class SlowRunner(FakeRunner):
    """Reports 1 s of output every tick until done or cancelled."""

    def __init__(self, seconds=40):
        super().__init__()
        self.seconds = seconds
        self.reached = 0.0

    async def run(self, args, *, duration_s, on_progress=None, cancel_event=None, on_spawn=None):
        if "-progress" not in args:          # subtitle remux
            return await super().run(args, duration_s=duration_s, on_progress=on_progress,
                                     cancel_event=cancel_event, on_spawn=on_spawn)
        for s in range(1, self.seconds + 1):
            if cancel_event is not None and cancel_event.is_set():
                return EncodeResult(cancelled=True, returncode=-1)
            self.reached = float(s)
            if on_progress:
                on_progress(EncodeProgress(progress=s / self.seconds, out_time_s=float(s),
                                           speed=1.0, eta_s=None))
            await asyncio.sleep(0.01)
        return await super().run(args, duration_s=duration_s, cancel_event=cancel_event)


def _setup(tmp_path, db, saving, runner):
    mgr, jobs_repo, scan_repo = _build(tmp_path, db, runner)
    calls = []

    def fake_measure(src, out, until, probe):
        calls.append(until)
        return gaincheck.GainProjection(video_ratio=1 - saving, saving=saving,
                                        src_video_bytes=4000.0)

    mgr._gain_measure = fake_measure
    mgr.gain_check_at_s, mgr.gain_poll_s, mgr.gain_min_duration_s = 5.0, 0.01, 0.0
    return mgr, jobs_repo, scan_repo, calls


async def _until_rest(jobs_repo, job_id):
    for _ in range(400):
        j = jobs_repo.get(job_id)
        if j.state in (JobState.FAILED, JobState.AWAITING_CONFIRMATION, JobState.CANCELLED):
            return j
        await asyncio.sleep(0.02)
    raise AssertionError(jobs_repo.get(job_id).state)


@pytest.mark.asyncio
async def test_a_weak_encode_stops_early_and_feeds_the_estimates(tmp_path, db):
    runner = SlowRunner()
    mgr, jobs_repo, scan_repo, calls = _setup(tmp_path, db, 0.08, runner)
    src = _make_source(tmp_path)
    mf = _persist_media(scan_repo, src)
    await mgr.start()
    job_id = jobs_repo.list(batch_id=mgr.enqueue([mf], Codec.X265, "Light"))[0].id
    job = await _until_rest(jobs_repo, job_id)
    assert job.state is JobState.FAILED
    assert job.error_message == "low gain: projected saving 8% (minimum 15%)"
    assert runner.reached < 20                      # stopped long before the end
    assert calls and calls[0] < runner.reached
    stored = scan_repo.get_by_id(mf.id)
    assert stored.user_excluded == "no_gain" and not stored.is_candidate
    assert len(CompressStatsRepo(db).all()) == 1    # its season's estimate learns from it
    assert src.stat().st_size == 5000
    assert not Path(tmp_path / "work" / f"job_{job_id}").exists()

    # "Encoder quand même": proposed again, encoded in full without the check.
    mgr.retry(job_id, force=True)
    assert scan_repo.get_by_id(mf.id).user_excluded is None
    calls.clear()
    job = await _until_rest(jobs_repo, job_id)
    assert job.state is JobState.AWAITING_CONFIRMATION and calls == []
    assert runner.reached == 40
    await mgr.stop()


@pytest.mark.asyncio
async def test_a_good_encode_goes_on_and_the_check_can_be_off(tmp_path, db):
    runner = SlowRunner()
    mgr, jobs_repo, scan_repo, calls = _setup(tmp_path, db, 0.6, runner)
    src = _make_source(tmp_path)
    mf = _persist_media(scan_repo, src)
    await mgr.start()
    job_id = jobs_repo.list(batch_id=mgr.enqueue([mf], Codec.X265, "Light"))[0].id
    job = await _until_rest(jobs_repo, job_id)
    assert job.state is JobState.AWAITING_CONFIRMATION and len(calls) == 1
    await mgr.stop()

    mgr._cfg_repo.set("min_saving_pct", 0)          # 0 = never
    assert not mgr._gain_check_wanted(job, mgr._probe_path(str(src)))


def test_projection_from_the_video_of_the_same_span():
    from vlo.core.models import ProbeResult
    src = ProbeResult(path="s", size_bytes=2_000_000_000, duration_s=2700.0, width=1920,
                      height=1080, fps=25.0, vcodec="hevc", pix_fmt="yuv420p", is_hdr=False,
                      is_dolby_vision=False, video_bitrate_bps=5_000_000,
                      overall_bitrate_bps=5_900_000)
    # Doctor Who S05 (x265 web): the encode keeps 92 % of the video.
    proj = gaincheck.project(src, 100_000_000, 92_000_000)
    video = 5_000_000 * 2700 / 8
    assert proj.saving == pytest.approx(video * 0.08 / 2e9)
    assert proj.saving < 0.10
    assert gaincheck.project(src, 0, 5) is None


@pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not installed")
def test_video_bytes_read_on_a_file_still_being_written(tmp_path):
    # A Matroska file being written has no index or final sizes yet: a finished
    # encode cut in the middle reads the same way.
    src = tmp_path / "src.mkv"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=20",
                    "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "4M", str(src)], check=True)
    full = tmp_path / "full.mkv"
    subprocess.run([FFMPEG, "-v", "error", "-i", str(src), "-c:v", "libx265", "-preset",
                    "ultrafast", "-crf", "30", "-x265-params", "log-level=0", str(full)],
                   check=True)
    growing = tmp_path / "growing.mkv"
    data = full.read_bytes()
    growing.write_bytes(data[: len(data) * 3 // 5])
    out_b = gaincheck.video_bytes_until(FFPROBE, str(growing), 8.0)
    src_b = gaincheck.video_bytes_until(FFPROBE, str(src), 8.0)
    assert out_b and src_b and out_b < src_b / 3
    whole = gaincheck.video_bytes_until(FFPROBE, str(full), 8.0)
    assert out_b == whole


def test_progress_follows_the_video_frames():
    # Doctor Who S05: out_time said 97 % while a quarter of the video was done.
    from vlo.encode.runner import EncodeRunner
    p = EncodeRunner._make_progress({"out_time_us": "2660000000", "frame": "17000",
                                     "speed": "0.3x"}, 2747.0)
    assert p.frame == 17000 and p.progress > 0.95


def test_the_check_clock_is_the_video_not_the_audio(tmp_path, db):
    mgr, _, _, _ = _setup(tmp_path, db, 0.5, FakeRunner())
    mgr._video_clock[1] = (25.0, 2747.0)
    mgr._on_progress(1, EncodeProgress(progress=0.97, out_time_s=2660.0, speed=0.3, eta_s=None,
                                       frame=17000))
    assert mgr._out_time[1] == pytest.approx(680.0)


@pytest.mark.asyncio
async def test_the_check_tries_again_when_the_output_is_not_readable_yet(tmp_path, db):
    runner = SlowRunner()
    mgr, jobs_repo, scan_repo, calls = _setup(tmp_path, db, 0.08, runner)
    first = mgr._gain_measure

    def late(src, out, until, probe):
        calls.append(until)
        return None if len(calls) < 3 else first(src, out, until, probe)

    mgr._gain_measure, mgr.gain_retry_s = late, 0.01
    src = _make_source(tmp_path)
    mf = _persist_media(scan_repo, src)
    await mgr.start()
    job_id = jobs_repo.list(batch_id=mgr.enqueue([mf], Codec.X265, "Light"))[0].id
    job = await _until_rest(jobs_repo, job_id)
    assert job.state is JobState.FAILED and job.error_message.startswith("low gain")
    assert len(calls) >= 4
    await mgr.stop()
