"""Thin wrapper around the ffprobe binary."""

from __future__ import annotations

import json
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
