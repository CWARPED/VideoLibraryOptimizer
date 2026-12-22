"""Preview command builders (pure)."""

from __future__ import annotations

from vlo.preview.commands import (
    build_frame_command,
    build_keyframe_command,
    build_stream_command,
    build_vtt_command,
    is_text_sub,
    parse_keyframe_output,
)


def _after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_copy_stream_keeps_video_and_converts_audio():
    a = build_stream_command(ffmpeg_bin="ffmpeg", path="o.mkv", start=12.5, audio=1, vcodec="hevc")
    assert _after(a, "-ss") == "12.500"
    assert a.index("-ss") < a.index("-i")  # input seek: fast
    assert _after(a, "-c:v") == "copy"
    assert _after(a, "-tag:v") == "hvc1"
    assert "0:a:1" in a and _after(a, "-c:a") == "aac" and _after(a, "-ac") == "2"
    assert "frag_keyframe+empty_moov+default_base_moof" in a
    assert a[-1] == "pipe:1"


def test_av1_copy_has_no_hevc_tag_and_no_seek_at_zero():
    a = build_stream_command(ffmpeg_bin="ffmpeg", path="o.mkv", vcodec="av1")
    assert "-tag:v" not in a and "-ss" not in a


def test_silent_stream():
    a = build_stream_command(ffmpeg_bin="ffmpeg", path="o.mkv", audio=None)
    assert "-c:a" not in a


def test_h264_mode_scales_down_and_tonemaps():
    a = build_stream_command(ffmpeg_bin="ffmpeg", path="o.mkv", mode="h264", tonemap=True)
    graph = _after(a, "-filter_complex")
    assert "tonemap=" in graph and "min(1080,ih)" in graph and graph.endswith("format=yuv420p[v]")
    assert _after(a, "-c:v") == "libx264"


def test_burned_subtitle_forces_reencode():
    a = build_stream_command(ffmpeg_bin="ffmpeg", path="o.mkv", mode="copy", burn_sub=2)
    graph = _after(a, "-filter_complex")
    assert graph.startswith("[0:V:0][0:s:2]overlay")
    assert _after(a, "-c:v") == "libx264"


def test_vtt_command():
    a = build_vtt_command(ffmpeg_bin="ffmpeg", path="o.mkv", sub=3, start=30)
    assert _after(a, "-map") == "0:s:3" and _after(a, "-f") == "webvtt" and _after(a, "-ss") == "30.000"


def test_frame_command_is_lossless_png():
    a = build_frame_command(ffmpeg_bin="ffmpeg", path="o.mkv", t=61)
    assert _after(a, "-c:v") == "png" and _after(a, "-frames:v") == "1"
    assert _after(a, "-vf") == "format=rgb24"


def test_text_sub_detection():
    assert is_text_sub("subrip") and is_text_sub("ass")
    assert not is_text_sub("hdmv_pgs_subtitle") and not is_text_sub("dvd_subtitle") and not is_text_sub(None)


def test_keyframe_lookup():
    a = build_keyframe_command(ffprobe_bin="ffprobe", path="o.mkv", t=50, window=30)
    assert _after(a, "-read_intervals") == "20.000%50.500"
    out = "20.000,K__\n21.0,___\n30.000,K__\n40.000,K_\n50.2,K__\n"
    assert parse_keyframe_output(out, 45) == 40.0
    assert parse_keyframe_output("", 45) == 45
