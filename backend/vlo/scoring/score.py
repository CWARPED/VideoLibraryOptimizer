"""Composite re-encode priority score (pure, no I/O)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..core.enums import Codec, MediaKind
from ..core.models import Classification, ProbeResult, ScoreResult
from .compress import CompressModel, season_key
from .estimate import estimate_output_bytes
from .reference import BASELINE_CRF, HDR_MULTIPLIER, bpp_target_for_height, expected_bpp_scale

# Overhead saturates at 8x the target bitrate (log2(8) == 3).
_OVERHEAD_LOG_CAP = 3.0


@dataclass(slots=True)
class ScoringConfig:
    bands: list[tuple[int, int, float]] | None = None
    animation_bands: list[tuple[int, int, float]] | None = None
    weight_overhead: float = 0.5
    weight_gain: float = 0.5
    gain_ref_gb: float = 10.0
    min_overhead_ratio: float = 1.1
    exclude_dolby_vision: bool = True
    exclude_hdr10_plus: bool = True
    # Codec+CRF the estimate is computed for; None -> baseline (representative) estimate.
    rank_codec: Codec | None = None
    rank_crf: int | None = None
    # Safety floor: never predict the video below this fraction of the source video.
    video_floor_ratio: float = 0.10
    # Output sizes learnt from this machine's finished encodes (None: table only).
    compress: CompressModel | None = None

    def bands_for(self, content_type: str) -> list[tuple[int, int, float]] | None:
        """Pick the bpp target table for the content type (falls back to live-action)."""
        if content_type == "animation" and self.animation_bands:
            return self.animation_bands
        return self.bands


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def compute_score(
    probe: ProbeResult, classification: Classification, config: ScoringConfig
) -> ScoreResult:
    """Compute the composite score and candidate eligibility for one file."""
    pixels_per_sec = probe.width * probe.height * probe.fps

    # Guard against unusable probe data.
    if pixels_per_sec <= 0 or probe.duration_s <= 0 or probe.video_bitrate_bps <= 0:
        return ScoreResult(
            bpp_real=0.0, bpp_target=0.0, overhead_ratio=0.0,
            est_out_bytes=probe.size_bytes, est_gain_bytes=0, score=0.0,
            excluded_reason="unknown bitrate/resolution",
        )

    # Some probes report a video bitrate heavier than the whole file (wrong
    # stream statistics): the file size is the upper bound.
    video_bps = probe.video_bitrate_bps
    if probe.size_bytes > 0:
        video_bps = min(video_bps, probe.size_bytes * 8.0 / probe.duration_s)

    bands = config.bands_for(classification.content_type)
    bpp_target = bpp_target_for_height(probe.height, bands)
    if probe.is_hdr:
        bpp_target *= HDR_MULTIPLIER

    bpp_real = video_bps / pixels_per_sec
    overhead_ratio = bpp_real / bpp_target if bpp_target > 0 else 0.0

    factor = (
        expected_bpp_scale(config.rank_codec, config.rank_crf)
        if config.rank_codec is not None and config.rank_crf is not None
        else 1.0
    )
    learnt = None
    if config.compress is not None:
        codec = config.rank_codec or Codec.X265
        film = classification.kind is MediaKind.MOVIE
        learnt = config.compress.video_bpp(
            codec=codec,
            crf=config.rank_crf if config.rank_crf is not None else BASELINE_CRF[codec],
            content_type=classification.content_type, film=film,
            group="" if film else (classification.series_slug or ""),
            target=bpp_target, src_bpp=bpp_real, src_codec=(probe.vcodec or "").lower(),
            sub="" if film else season_key(classification.series_slug or "",
                                           classification.season, probe.vcodec or ""),
        )
    def out_bytes(learnt_bpp: float | None) -> int:
        return estimate_output_bytes(
            size_src_bytes=probe.size_bytes,
            video_bitrate_bps=video_bps,
            bpp_target=bpp_target,
            pixels_per_sec=pixels_per_sec,
            duration_s=probe.duration_s,
            crf_factor=factor,
            video_floor_ratio=config.video_floor_ratio,
            learnt_bpp=learnt_bpp,
        )

    est_out = out_bytes(learnt)
    est_gain = max(0, probe.size_bytes - est_out)
    # Eligibility stays on the reference table: the learnt model lowers a gain
    # (down to nothing for kinds of files it has never seen encoded), it must
    # not make a file vanish from the lists.
    table_gain = est_gain if learnt is None else max(0, probe.size_bytes - out_bytes(None))

    # Exclusions (still computed so the UI can show why).
    excluded: str | None = None
    if probe.is_truncated:
        # Interrupted download: the encode would be cut short and refused by
        # the duration check after hours of work. Only a new copy helps.
        excluded = (f"incomplete source: video ends at {probe.content_end_s:.0f} s "
                    f"of {probe.duration_s:.0f} s")
    elif config.exclude_dolby_vision and probe.is_dolby_vision:
        excluded = "Dolby Vision (excluded by default)"
    elif config.exclude_hdr10_plus and probe.is_hdr10_plus:
        # Neither encoder path keeps the per-scene metadata: the file would
        # silently fall back to plain HDR10.
        excluded = "HDR10+ (excluded by default)"
    elif overhead_ratio < config.min_overhead_ratio:
        excluded = "already efficient"
    elif table_gain <= 0:
        excluded = "no estimated gain"

    overhead_comp = _clamp(math.log2(overhead_ratio), 0.0, _OVERHEAD_LOG_CAP) / _OVERHEAD_LOG_CAP \
        if overhead_ratio > 0 else 0.0
    gain_gb = est_gain / 1e9
    gain_comp = _clamp(gain_gb / config.gain_ref_gb, 0.0, 1.0) if config.gain_ref_gb > 0 else 0.0

    score = 100.0 * (config.weight_overhead * overhead_comp + config.weight_gain * gain_comp)

    return ScoreResult(
        bpp_real=bpp_real,
        bpp_target=bpp_target,
        overhead_ratio=overhead_ratio,
        est_out_bytes=est_out,
        est_gain_bytes=est_gain,
        score=round(score, 2),
        excluded_reason=excluded,
    )
