"""ffmpeg/ffprobe argument lists for the in-browser preview (pure, no I/O).

The preview lets the user check a finished encode before replacing the
original: play it with any audio/subtitle track, and compare still frames of
the original and the encode. Browsers only play a few formats, so:

- video is stream-copied when the browser says it can decode it (AV1, and HEVC
  on some machines), otherwise re-encoded to H.264 (``mode="h264"``) — that
  copy then no longer shows the encode's exact image, the UI says so;
- audio is always converted to stereo AAC (AC3/DTS/TrueHD don't play);
- text subtitles are served as WebVTT; bitmap ones (PGS/VobSub) can't be
  converted to text and are burned into the picture (forces ``h264``).

The output container is fragmented MP4 written to stdout, so playback starts
before ffmpeg is done. Seeking restarts the stream at a new ``start``.
"""

from __future__ import annotations

# Subtitle codecs ffmpeg can convert to WebVTT (text based).
TEXT_SUB_CODECS = frozenset({"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"})

# Fragmented MP4, playable while it's being written.
_FMP4 = ["-f", "mp4", "-movflags", "frag_keyframe+empty_moov+default_base_moof"]

# HDR (PQ/HLG) -> SDR, so previews of HDR files don't look grey and washed out.
TONEMAP_CHAIN = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)

PREVIEW_MAX_HEIGHT = 1080  # re-encoded previews are capped (real-time on any PC)


def is_text_sub(codec: str | None) -> bool:
    return (codec or "").lower() in TEXT_SUB_CODECS


def _ts(seconds: float) -> str:
    return f"{max(0.0, float(seconds)):.3f}"


def _picture_filters(*, tonemap: bool, max_height: int | None) -> list[str]:
    chain: list[str] = []
    if tonemap:
        chain.append(TONEMAP_CHAIN)
    if max_height:
        # Never upscale; -2 keeps the width even (required by yuv420p).
        chain.append(f"scale=-2:'min({max_height},ih)'")
    chain.append("format=yuv420p")
    return chain


def build_stream_command(
    *,
    ffmpeg_bin: str,
    path: str,
    start: float = 0.0,
    audio: int | None = 0,
    mode: str = "copy",
    vcodec: str = "",
    burn_sub: int | None = None,
    tonemap: bool = False,
) -> list[str]:
    """Stream ``path`` from ``start`` as fragmented MP4 on stdout.

    ``audio`` / ``burn_sub`` are per-type indexes (``0:a:N`` / ``0:s:N``);
    ``audio=None`` gives a silent stream. ``mode="copy"`` keeps the video
    stream as is (the caller checked the browser can decode ``vcodec``);
    ``"h264"`` re-encodes it, which a burned-in subtitle always needs.
    """
    if burn_sub is not None:
        mode = "h264"
    if mode not in ("copy", "h264"):
        raise ValueError(f"unknown preview mode: {mode}")

    args = [ffmpeg_bin, "-hide_banner", "-nostdin", "-v", "error"]
    if start > 0:
        args += ["-ss", _ts(start)]
    args += ["-i", path]

    if mode == "copy":
        args += ["-map", "0:V:0", "-c:v", "copy"]
        if vcodec == "hevc":
            args += ["-tag:v", "hvc1"]  # the MP4 tag browsers expect for HEVC
    else:
        pic = ",".join(_picture_filters(tonemap=tonemap, max_height=PREVIEW_MAX_HEIGHT))
        if burn_sub is not None:
            # Bitmap subtitles are drawn at full size, centred, before scaling.
            graph = (f"[0:V:0][0:s:{int(burn_sub)}]overlay=(W-w)/2:(H-h)/2:"
                     f"eof_action=pass,{pic}[v]")
        else:
            graph = f"[0:V:0]{pic}[v]"
        args += [
            "-filter_complex", graph, "-map", "[v]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-g", "48",  # short fragments: playback starts within ~2 s
        ]

    if audio is not None:
        args += ["-map", f"0:a:{int(audio)}", "-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    args += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    args += ["-avoid_negative_ts", "make_zero"]
    args += _FMP4 + ["pipe:1"]
    return args


def build_vtt_command(*, ffmpeg_bin: str, path: str, sub: int, start: float = 0.0) -> list[str]:
    """Text subtitle track ``0:s:sub`` as WebVTT, timed from ``start`` (= 0 s)."""
    args = [ffmpeg_bin, "-hide_banner", "-nostdin", "-v", "error"]
    if start > 0:
        args += ["-ss", _ts(start)]
    args += ["-i", path, "-map", f"0:s:{int(sub)}", "-c:s", "webvtt", "-f", "webvtt", "pipe:1"]
    return args


def build_frame_command(
    *, ffmpeg_bin: str, path: str, t: float, tonemap: bool = False
) -> list[str]:
    """One full-resolution, lossless PNG of the frame shown at ``t`` seconds.

    Input seeking in ffmpeg is frame accurate (it decodes from the previous
    keyframe), so the original and the encode give the same picture.
    """
    pic = ",".join(_picture_filters(tonemap=tonemap, max_height=None)).replace(
        "format=yuv420p", "format=rgb24"
    )
    return [
        ffmpeg_bin, "-hide_banner", "-nostdin", "-v", "error",
        "-ss", _ts(t), "-i", path,
        "-map", "0:V:0", "-frames:v", "1", "-vf", pic,
        "-c:v", "png", "-f", "image2pipe", "pipe:1",
    ]


def build_keyframe_command(*, ffprobe_bin: str, path: str, t: float, window: float = 30.0) -> list[str]:
    """List video packets (time + flags) in the ``window`` seconds before ``t``."""
    lo = max(0.0, t - window)
    return [
        ffprobe_bin, "-v", "error", "-select_streams", "V:0",
        "-read_intervals", f"{_ts(lo)}%{_ts(t + 0.5)}",
        "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", path,
    ]


def parse_keyframe_output(text: str, t: float) -> float:
    """Latest keyframe time <= ``t`` from :func:`build_keyframe_command` output.

    A stream-copied video can only start on a keyframe; starting the audio and
    the subtitles at that same time keeps everything in sync. Falls back to
    ``t`` when no keyframe is listed.
    """
    best: float | None = None
    for line in text.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2 or "K" not in parts[1]:
            continue
        try:
            pts = float(parts[0])
        except ValueError:
            continue
        if pts <= t + 0.001 and (best is None or pts > best):
            best = pts
    return best if best is not None else t
