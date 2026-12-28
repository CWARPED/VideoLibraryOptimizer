"""Thin wrapper around the ffprobe binary."""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from ..core.errors import ProbeError


def run_ffprobe(ffprobe_bin: str, path: str, *, timeout: float = 120.0) -> dict[str, Any]:
    """Run ffprobe and return the parsed JSON (format + streams + chapters).

    Raises ProbeError on a non-zero exit or unparseable output.
    """
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-hide_banner",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:  # binary missing
        raise ProbeError(f"ffprobe binary not found: {ffprobe_bin}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProbeError(f"ffprobe timed out for {path}") from exc

    if proc.returncode != 0:
        raise ProbeError(
            f"ffprobe failed for {path} (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"ffprobe returned invalid JSON for {path}") from exc


# Demuxer messages of a file whose data stops before its announced end.
_CUT_SHORT = re.compile(r"ended prematurely|partial file", re.IGNORECASE)


def content_end_s(ffprobe_bin: str, path: str, *, timeout: float = 20.0) -> float:
    """Where the video stops when the file is cut short, else -1.

    A file cut short (interrupted download) still announces its full duration
    in its header. Seeking to the end and reading the last packets of the
    first video stream tells: the demuxer then reports the missing data
    ("File ended prematurely") and the last packet gives the real end. Takes
    under a second, even on the NAS.

    Only a file the demuxer reports as cut short gets an end: on the library
    (13,965 files) every video ending early without that report was complete
    (longer audio or subtitles, wrong header duration). -1 = complete or
    unknown (failure, timeout: a seek that falls back to reading the whole
    file is given up).
    """
    cmd = [
        ffprobe_bin, "-v", "error", "-hide_banner",
        "-select_streams", "v:0",
        "-read_intervals", "99999999%",
        "-show_entries", "format=start_time:packet=pts_time,dts_time",
        "-print_format", "json",
        path,
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False,
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return -1.0
    if not _CUT_SHORT.search(proc.stderr or ""):
        return -1.0
    times: list[float] = []
    for pkt in data.get("packets") or []:
        for key in ("pts_time", "dts_time"):
            try:
                times.append(float(pkt[key]))
                break
            except (KeyError, TypeError, ValueError):
                continue
    if not times:
        return -1.0
    try:
        start = float((data.get("format") or {}).get("start_time") or 0.0)
    except (TypeError, ValueError):
        start = 0.0
    return max(0.0, max(times) - start)


# mov/mp4 demuxer debug line, one per edit-list entry (libavformat/mov.c).
_EDIT = re.compile(r"Processing st: (\d+), edit list \d+ - media time: (-?\d+), duration: (\d+)")


def repeated_edits(log: str) -> bool:
    """True when an MP4/MOV edit list plays the same segment of a stream twice.

    Some old muxers (mp4creator 1.6) wrote two identical entries: ffmpeg then
    reads the whole video twice (a 4:26 episode comes out 8:52 long) while
    players and the container's duration say 4:26. Empty edits (media time -1,
    a start delay) are normal and ignored.
    """
    seen: set[tuple[str, str]] = set()
    for stream, media_time, _ in _EDIT.findall(log):
        if int(media_time) < 0:
            continue
        if (stream, media_time) in seen:
            return True
        seen.add((stream, media_time))
    return False


def has_repeated_edits(ffprobe_bin: str, path: str, *, timeout: float = 60.0) -> bool:
    """Read the container header and look for a repeated edit-list segment."""
    try:
        proc = subprocess.run(
            [ffprobe_bin, "-hide_banner", "-v", "debug", "-i", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return repeated_edits(proc.stderr)


# Frames read to look for HDR10+: the metadata sits on every frame of such a
# file, a few are read in case the first ones carry none.
_HDR10_PLUS_FRAMES = 3


def has_hdr10_plus(ffprobe_bin: str, path: str, *, timeout: float = 120.0) -> bool:
    """True if the first video frames carry HDR10+ (SMPTE 2094-40) metadata.

    HDR10+ is not visible in the stream description: ffprobe only reports it as
    side data of decoded frames. Any failure answers False (the file is then
    treated as plain HDR10), a scan must not fail on this extra look.
    """
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-hide_banner",
        "-select_streams", "v:0",
        "-read_intervals", f"%+#{_HDR10_PLUS_FRAMES}",
        "-show_frames",
        "-print_format", "json",
        path,
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False,
        )
        frames = json.loads(proc.stdout).get("frames") or []
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return False
    for frame in frames:
        for sd in frame.get("side_data_list") or []:
            kind = str(sd.get("side_data_type") or "").lower()
            if "2094-40" in kind or "hdr10+" in kind:
                return True
    return False
