"""Early gain check: how much an encode will save, read a few minutes in.

The share of the video an encode keeps is set in its first minutes and holds to
the end: on 31 finished jobs of the library, the ratio of output to source
video over the first 300 s matched the whole file within ~0.05 (Doctor Who S05,
a x265 web release: 0.92 early, 0.90-0.93 in the end; h264 sources 0.15-0.30).
Both files are read on the video stream only: sources often carry their audio
far ahead of the video in the file, and the audio is copied anyway.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from ..core.models import ProbeResult

CHECK_AT_S = 180.0      # output seconds encoded before the check
MIN_DURATION_S = 600.0  # shorter files are not checked (the check would cost too much of them)
DEFAULT_MIN_SAVING_PCT = 15.0


@dataclass(slots=True)
class GainProjection:
    video_ratio: float      # output video / source video over the checked span
    saving: float           # projected share of the whole file saved (0..1)
    src_video_bytes: float  # source video, whole file


def video_bytes_until(ffprobe_bin: str, path: str, until_s: float, *,
                      timeout: float = 120.0) -> int | None:
    """Bytes of the first video stream's packets up to ``until_s`` seconds."""
    cmd = [ffprobe_bin, "-v", "error", "-hide_banner", "-select_streams", "v:0",
           "-read_intervals", f"%+{until_s:.3f}", "-show_entries", "packet=size",
           "-of", "csv=p=0", path]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    total = 0
    for line in proc.stdout.split():
        line = line.strip().rstrip(",")
        if line.isdigit():
            total += int(line)
    return total or None


def source_video_bytes(src: ProbeResult) -> float:
    """Video part of the source, the bitrate being capped by the file size
    (some probes report a stale, too high figure)."""
    if src.duration_s <= 0:
        return 0.0
    video = src.video_bitrate_bps * src.duration_s / 8.0
    return min(video, src.size_bytes * 0.98) if src.size_bytes > 0 else video


def project(src: ProbeResult, src_bytes: int, out_bytes: int) -> GainProjection | None:
    """Whole-file saving from the video bytes of the same span in both files."""
    if src_bytes <= 0 or out_bytes <= 0 or src.size_bytes <= 0:
        return None
    ratio = out_bytes / src_bytes
    video = source_video_bytes(src)
    out_size = src.size_bytes - video * (1.0 - ratio)
    return GainProjection(video_ratio=ratio, saving=1.0 - out_size / src.size_bytes,
                          src_video_bytes=video)


def measure(ffprobe_bin: str, src_path: str, out_path: str, until_s: float,
            src: ProbeResult) -> GainProjection | None:
    """Read both files up to ``until_s`` and project the saving (None = unknown)."""
    out_b = video_bytes_until(ffprobe_bin, out_path, until_s)
    src_b = video_bytes_until(ffprobe_bin, src_path, until_s)
    if out_b is None or src_b is None:
        return None
    return project(src, src_b, out_b)
