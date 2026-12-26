"""MP4 edit lists that repeat a segment (old mp4creator files)."""

from __future__ import annotations

from vlo.core.enums import Codec
from vlo.core.models import ProbeResult
from vlo.encode.ffmpeg_cmd import (
    build_encode_command,
    build_subtitle_mux_command,
    source_input_options,
)
from vlo.probe.ffprobe import repeated_edits

_P = "[mov,mp4,m4a,3gp,3g2,mj2 @ 0x55] "

# La Linea 001.mp4 (mp4creator 1.6.1d): the video segment is listed twice.
LA_LINEA = (
    _P + "Processing st: 0, edit list 0 - media time: 0, duration: 23929200\n"
    + _P + "Processing st: 0, edit list 1 - media time: 0, duration: 23929200\n"
)
# A normal web release: empty edits (start delays) then the content.
WEB_RELEASE = (
    _P + "Processing st: 0, edit list 0 - media time: 7507, duration: 115611750\n"
    + _P + "Processing st: 1, edit list 0 - media time: -1, duration: 768\n"
    + _P + "Processing st: 1, edit list 1 - media time: 0, duration: 61659648\n"
    + _P + "Processing st: 2, edit list 0 - media time: -1, duration: 1536\n"
    + _P + "Processing st: 2, edit list 1 - media time: 0, duration: 61658112\n"
    + _P + "Processing st: 3, edit list 0 - media time: 0, duration: 113011830\n"
)


def test_repeated_segment_detected_only_when_a_stream_plays_it_twice():
    assert repeated_edits(LA_LINEA)
    assert not repeated_edits(WEB_RELEASE)
    assert not repeated_edits("")
    assert not repeated_edits(_P + "Processing st: 0, edit list 0 - media time: -1, duration: 5\n" * 2)


def _probe() -> ProbeResult:
    return ProbeResult(path="s.mp4", size_bytes=1, duration_s=10.0, width=640, height=480,
                       fps=25.0, vcodec="mpeg4", pix_fmt="yuv420p", is_hdr=False,
                       is_dolby_vision=False, video_bitrate_bps=1, overall_bitrate_bps=1)


def test_input_options_go_before_the_source_input():
    opts = source_input_options(repeated_edits=True)
    assert opts == ["-advanced_editlist", "0"]
    assert source_input_options(repeated_edits=False) == []
    enc = build_encode_command(ffmpeg_bin="ffmpeg", input_path="s.mp4", output_path="o.mkv",
                               codec=Codec.X265, crf=20, preset="slow", probe=_probe(),
                               input_options=opts)
    i = enc.index("-i")
    assert enc[i - 2:i + 2] == ["-advanced_editlist", "0", "-i", "s.mp4"]
    mux = build_subtitle_mux_command(ffmpeg_bin="ffmpeg", video_audio_path="v.mkv",
                                     source_path="s.mp4", output_path="o.mkv", probe=_probe(),
                                     source_options=opts)
    assert mux[mux.index("s.mp4") - 3:mux.index("s.mp4") + 1] == ["-advanced_editlist", "0", "-i", "s.mp4"]
    assert mux[mux.index("v.mkv") - 1] == "-i" and mux[mux.index("v.mkv") - 2] == "-y"
