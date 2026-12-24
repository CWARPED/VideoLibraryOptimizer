"""Preview API against real ffmpeg: a job waiting for confirmation."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vlo.config import Settings
from vlo.core.enums import Codec, JobState
from vlo.core.models import Job
from vlo.deps import build_app_state
from vlo.main import create_app

pytestmark = pytest.mark.integration

FFMPEG = shutil.which("ffmpeg")
requires_ffmpeg = pytest.mark.skipif(not (FFMPEG and shutil.which("ffprobe")), reason="ffmpeg not found")


def _clip(path: Path, srt: Path, vcodec: list[str]) -> None:
    subprocess.run([
        FFMPEG, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=880:duration=6",
        "-i", str(srt),
        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
        *vcodec, "-c:a", "aac", "-c:s", "srt", "-g", "24", str(path),
    ], check=True)


@pytest.fixture
def setup(tmp_path: Path):
    work = tmp_path / "work" / "job_1"
    work.mkdir(parents=True)
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:04,000\nBonjour\n", encoding="utf-8")
    _clip(work / "Movie.mkv", srt, ["-c:v", "libx264"])
    _clip(work / "out.mkv", srt, ["-c:v", "libx265", "-x265-params", "log-level=error"])
    settings = Settings(queue_manual_start=False, db_path=tmp_path / "t.db", work_dir=tmp_path / "work", trusted_hosts=["testclient"])
    state = build_app_state(settings)
    job_id = state.jobs_repo.create(Job(
        id=None, media_file_id=None, source_path=str(tmp_path / "lib" / "Movie.mkv"),
        codec=Codec.X265, profile_name="Light", crf=22, preset="slow",
        state=JobState.AWAITING_CONFIRMATION, work_dir=str(work),
        out_path_local=str(work / "out.mkv"),
    ))
    state.jobs_repo.update(job_id, state=JobState.AWAITING_CONFIRMATION,
                           work_dir=str(work), out_path_local=str(work / "out.mkv"))
    app = create_app(state)
    with TestClient(app) as c:
        yield c, state, job_id
    state.db.close()


@requires_ffmpeg
def test_info_lists_tracks(setup):
    c, _, jid = setup
    r = c.get(f"/api/jobs/{jid}/preview")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["out"]["video"]["codec"] == "hevc" and d["src"]["video"]["codec"] == "h264"
    assert len(d["out"]["audio"]) == 2
    assert d["out"]["subs"][0]["text"] is True


@requires_ffmpeg
def test_stream_is_playable_mp4(setup, tmp_path):
    c, state, jid = setup
    r = c.get(f"/api/jobs/{jid}/preview/stream", params={"which": "out", "audio": 1, "start": 2, "mode": "h264"})
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    f = tmp_path / "p.mp4"
    f.write_bytes(r.content)
    probe = state.probe_service.probe(str(f))
    assert probe.vcodec == "h264" and probe.n_audio == 1
    assert 3.0 < probe.duration_s < 4.6
    assert state.preview.active_streams() == 0  # process reaped


@requires_ffmpeg
def test_copy_stream_keeps_hevc(setup, tmp_path):
    c, state, jid = setup
    r = c.get(f"/api/jobs/{jid}/preview/stream", params={"which": "out", "mode": "copy"})
    f = tmp_path / "c.mp4"
    f.write_bytes(r.content)
    assert state.probe_service.probe(str(f)).vcodec == "hevc"


@requires_ffmpeg
def test_seek_snaps_to_keyframe(setup):
    c, _, jid = setup
    r = c.get(f"/api/jobs/{jid}/preview/seek", params={"which": "src", "t": 3.5, "mode": "copy"})
    assert r.json()["start"] == pytest.approx(3.0, abs=0.05)  # -g 24 at 24 fps
    r = c.get(f"/api/jobs/{jid}/preview/seek", params={"t": 3.5, "mode": "h264"})
    assert r.json()["start"] == 3.5


@requires_ffmpeg
def test_subs_as_webvtt(setup):
    c, _, jid = setup
    r = c.get(f"/api/jobs/{jid}/preview/subs", params={"sub": 0, "start": 0.5})
    assert r.status_code == 200
    assert r.text.startswith("WEBVTT") and "Bonjour" in r.text
    # The cue starts at 1.0 s, so 0.5 s after the seek point. Older ffmpeg
    # builds shift it by the audio priming delay (23 ms): not visible.
    m = re.search(r"00:00\.(\d{3}) -->", r.text)
    assert m and abs(int(m.group(1)) - 500) <= 50


@requires_ffmpeg
def test_frame_png_same_size_for_both(setup):
    c, _, jid = setup
    for which in ("src", "out"):
        r = c.get(f"/api/jobs/{jid}/preview/frame", params={"which": which, "t": 2})
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert int.from_bytes(r.content[16:20], "big") == 320  # IHDR width


def test_only_for_jobs_awaiting_confirmation(setup):
    c, state, jid = setup
    state.jobs_repo.update(jid, state=JobState.DONE)
    assert c.get(f"/api/jobs/{jid}/preview").status_code == 409
    assert c.get("/api/jobs/999/preview").status_code == 404
