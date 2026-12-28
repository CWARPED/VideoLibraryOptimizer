"""Convenience probe service: stat + ffprobe + parse into a ProbeResult."""

from __future__ import annotations

import os

from ..core.models import ProbeResult
from .ffprobe import content_end_s, has_hdr10_plus, run_ffprobe
from .parser import parse_probe


class ProbeService:
    def __init__(self, ffprobe_bin: str) -> None:
        self._ffprobe = ffprobe_bin

    def probe(self, path: str, size: int | None = None) -> ProbeResult:
        if size is None:
            size = os.path.getsize(path)
        data = run_ffprobe(self._ffprobe, path)
        probe = parse_probe(data, path, size)
        if probe.duration_s > 0:
            probe.content_end_s = content_end_s(self._ffprobe, path)
        # HDR10+ rides on PQ video only; one more (short) ffprobe for those files.
        is_pq = (probe.color_transfer or "").lower() == "smpte2084"
        probe.is_hdr10_plus = is_pq and has_hdr10_plus(self._ffprobe, path)
        return probe
