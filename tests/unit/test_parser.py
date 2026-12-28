"""Tests for the ffprobe JSON parser (pure, no ffprobe needed)."""

from __future__ import annotations

from vlo.probe.parser import parse_fraction, parse_probe


def test_parse_fraction():
    assert abs(parse_fraction("24000/1001") - 23.976) < 0.01
    assert parse_fraction("25/1") == 25.0
    assert parse_fraction("30") == 30.0
    assert parse_fraction("0/0") == 0.0
    assert parse_fraction(None) == 0.0
    assert parse_fraction("") == 0.0


def _mkv_two_audio():
    return {
        "format": {"duration": "3600.0", "bit_rate": "10000000", "size": "4500000000"},
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "r_frame_rate": "24000/1001",
                "pix_fmt": "yuv420p",
            },
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": "dts",
                "profile": "DTS-HD MA",
                "channels": 6,
                "tags": {"language": "fre", "BPS-eng": "1536000"},
            },
            {
                "index": 2,
                "codec_type": "audio",
                "codec_name": "ac3",
                "channels": 6,
                "bit_rate": "640000",
                "tags": {"language": "eng"},
            },
            {
                "index": 3,
                "codec_type": "subtitle",
                "codec_name": "hdmv_pgs_subtitle",
                "tags": {"language": "fre"},
                "disposition": {"default": 1},
            },
        ],
    }


def test_parse_basic_mkv():
    p = parse_probe(_mkv_two_audio(), "X.mkv", 4_500_000_000)
    assert p.width == 1920 and p.height == 1080
    assert abs(p.fps - 23.976) < 0.01
    assert p.vcodec == "h264"
    assert p.n_audio == 2
    assert p.n_subs == 1
    assert p.audio[0].language == "fre"
    assert p.audio[0].profile == "DTS-HD MA"  # captured for lossless detection
    assert p.audio[0].bitrate_bps == 1_536_000  # from BPS-eng tag
    assert p.audio[1].bitrate_bps == 640_000
    assert p.subs[0].codec == "hdmv_pgs_subtitle"
    assert p.subs[0].default is True
    # video bitrate = overall - audio = 10_000_000 - (1_536_000 + 640_000)
    assert p.video_bitrate_bps == 10_000_000 - 2_176_000


def test_video_bitrate_falls_back_to_overall_when_no_audio_bitrate():
    data = _mkv_two_audio()
    # Strip audio bitrate info -> can't subtract, attribute ~97% to video.
    for st in data["streams"]:
        st.pop("bit_rate", None)
        st.pop("tags", None)
    p = parse_probe(data, "X.mkv", 4_500_000_000)
    assert p.video_bitrate_bps == int(10_000_000 * 0.97)


def test_overall_bitrate_computed_from_size_when_absent():
    data = _mkv_two_audio()
    data["format"].pop("bit_rate")
    p = parse_probe(data, "X.mkv", 9_000_000_000)  # 9 GB / 3600s
    assert p.overall_bitrate_bps == int(9_000_000_000 * 8 / 3600)


def test_hdr_detection():
    data = _mkv_two_audio()
    data["streams"][0]["color_transfer"] = "smpte2084"
    data["streams"][0]["color_primaries"] = "bt2020"
    p = parse_probe(data, "X.mkv", 4_500_000_000)
    assert p.is_hdr is True
    assert p.is_dolby_vision is False


def test_dolby_vision_detection_via_tag():
    data = _mkv_two_audio()
    data["streams"][0]["codec_tag_string"] = "dvhe"
    p = parse_probe(data, "X.mkv", 4_500_000_000)
    assert p.is_dolby_vision is True


def test_dolby_vision_detection_via_side_data():
    data = _mkv_two_audio()
    data["streams"][0]["side_data_list"] = [
        {"side_data_type": "DOVI configuration record", "dv_profile": 8}
    ]
    p = parse_probe(data, "X.mkv", 4_500_000_000)
    assert p.is_dolby_vision is True


def test_cover_art_video_stream_skipped():
    data = _mkv_two_audio()
    # Insert a cover-art "video" stream before the real one.
    data["streams"].insert(
        0,
        {
            "index": 9,
            "codec_type": "video",
            "codec_name": "mjpeg",
            "width": 600,
            "height": 900,
            "disposition": {"attached_pic": 1},
        },
    )
    p = parse_probe(data, "X.mkv", 4_500_000_000)
    assert p.vcodec == "h264"  # real stream, not the mjpeg cover
    assert p.width == 1920


def test_mp4_mov_text_subtitle():
    data = {
        "format": {"duration": "1200.0", "bit_rate": "5000000"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264",
             "width": 1280, "height": 720, "r_frame_rate": "25/1"},
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "bit_rate": "128000"},
            {"index": 2, "codec_type": "subtitle", "codec_name": "mov_text",
             "tags": {"language": "eng"}},
        ],
    }
    p = parse_probe(data, "X.mp4", 750_000_000)
    assert p.subs[0].codec == "mov_text"
    assert p.n_subs == 1


# --- HDR10+ (frame side data, read by a second ffprobe call) ---------------
def _fake_ffprobe(monkeypatch, stdout: str, calls: list | None = None):
    import subprocess

    from vlo.probe import ffprobe

    def run(cmd, **kwargs):
        if calls is not None:
            calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(ffprobe.subprocess, "run", run)


def test_hdr10_plus_found_in_frame_side_data(monkeypatch):
    import json

    from vlo.probe.ffprobe import has_hdr10_plus

    frames = {"frames": [{"side_data_list": [
        {"side_data_type": "Mastering display metadata"},
        {"side_data_type": "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"},
    ]}]}
    calls: list = []
    _fake_ffprobe(monkeypatch, json.dumps(frames), calls)
    assert has_hdr10_plus("ffprobe", "X.mkv") is True
    assert "-show_frames" in calls[0] and "-read_intervals" in calls[0]


def test_plain_hdr10_frames_are_not_hdr10_plus(monkeypatch):
    import json

    from vlo.probe.ffprobe import has_hdr10_plus

    frames = {"frames": [{"side_data_list": [
        {"side_data_type": "Mastering display metadata"},
        {"side_data_type": "Content light level metadata"},
    ]}, {}]}
    _fake_ffprobe(monkeypatch, json.dumps(frames))
    assert has_hdr10_plus("ffprobe", "X.mkv") is False


def test_hdr10_plus_look_never_fails_a_probe(monkeypatch):
    from vlo.probe.ffprobe import has_hdr10_plus

    _fake_ffprobe(monkeypatch, "not json")
    assert has_hdr10_plus("ffprobe", "X.mkv") is False
    assert has_hdr10_plus("ffprobe-absent-for-this-test", "X.mkv") is False


def test_probe_service_only_looks_for_hdr10_plus_on_pq_video(monkeypatch):
    from vlo.probe import service

    looked: list[str] = []

    def fake_look(_bin, path):
        looked.append(path)
        return True

    sdr = _mkv_two_audio()
    pq = _mkv_two_audio()
    pq["streams"][0]["color_transfer"] = "smpte2084"
    pq["streams"][0]["color_primaries"] = "bt2020"
    monkeypatch.setattr(service, "has_hdr10_plus", fake_look)
    monkeypatch.setattr(service, "run_ffprobe", lambda _bin, path: pq if path == "PQ.mkv" else sdr)
    svc = service.ProbeService("ffprobe")

    assert svc.probe("SDR.mkv", 1_000).is_hdr10_plus is False
    assert looked == []
    assert svc.probe("PQ.mkv", 1_000).is_hdr10_plus is True
    assert looked == ["PQ.mkv"]
