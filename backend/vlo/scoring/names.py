"""What a release name says about its file (pure)."""

from __future__ import annotations

import os
import re

_HEVC = re.compile(r"(?<![a-z0-9])(x265|hevc|h\.?265)(?![a-z0-9])", re.IGNORECASE)
_H264 = re.compile(r"(?<![a-z0-9])(x264|avc|h\.?264)(?![a-z0-9])", re.IGNORECASE)
_AV1 = re.compile(r"(?<![a-z0-9])av1(?![a-z0-9])", re.IGNORECASE)


def codec_from_name(path: str) -> str:
    """Video codec named in a release file name (ffprobe's name), "" if none."""
    name = os.path.basename(path)
    if _HEVC.search(name):
        return "hevc"
    if _AV1.search(name):
        return "av1"
    if _H264.search(name):
        return "h264"
    return ""
