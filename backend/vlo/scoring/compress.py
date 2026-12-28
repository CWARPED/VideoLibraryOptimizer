"""Output size learnt from finished encodes (pure, no I/O).

The reference table gives the bitrate a *clean* source ends at. A constant
quality encode (CRF) does not bring every file down to it: a heavy, grainy
Blu-ray remux keeps much of its weight (Akira: 16 GB -> 13.9 GB at CRF 20,
where the table alone predicted 2 GB). Each finished encode is therefore kept
as (source video bpp, output video bpp) and fitted as

    log(out / expected) = a + b·log(source / target) + animation + film

``target`` being the table's bpp for the file and ``expected`` that target at
the encode's codec and CRF (the "6 CRF halve the bitrate" rule: only one CRF
per profile is ever measured, so the rule carries a model to other profiles).
Episodes of a series compress alike: the gap between a series' finished
encodes and the model is applied to its next episodes, and the gap of the
same season from the same source codec wins over it when there is one (Doctor
Who S05, a x265 web release, kept 92 % of its video while the h264 seasons of
the same series lost 80 %). A source already in HEVC/AV1/VP9 is a term of the
key of that season gap.

The model only ever *raises* an estimate: an output is never predicted below
the table's expectation, nor above its source. On 68 real encodes the table
alone promised 322 GB of gain where 197 GB came; see the tests for the
backtest figures.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from ..core.enums import Codec
from ..core.fit import ridge
from .reference import expected_bpp_scale

FIT_MIN = 12            # encodes needed before the model is used
_KEEP = 400             # most recent encodes used
_GROUP_SHRINK = 1.0     # a series' own gap counts n / (n + this)
_GROUP_MAX = math.log(2.5)
_SUB_MAX = math.log(4.0)    # a season can sit further from the fit than a series
_SUB_SHRINK = 0.1       # ... and its episodes look alike: trusted from the first one
def season_key(group: str, season: int | None, src_codec: str) -> str:
    """Key of the episodes of one season from one source codec ("" for films)."""
    if not group:
        return ""
    return f"{group}|s{season if season is not None else ''}|{(src_codec or '').lower()}"


@dataclass(slots=True)
class CompressSample:
    codec: str
    crf: int
    content_type: str
    film: bool
    group: str          # series slug ("" = none)
    height: int
    hdr: bool
    src_bpp: float      # video bits per pixel of the source
    out_bpp: float      # ... and of the encode
    src_codec: str = ""  # video codec of the source ("" = unknown)
    sub: str = ""        # season key (season_key), "" for films


def measure(*, size_src: int | None, size_out: int | None, out_video_bps: float | None,
            width: int | None, height: int | None, fps: float | None,
            duration_s: float | None) -> tuple[float, float] | None:
    """(source video bpp, output video bpp) of a finished encode.

    Audio, subtitles and container are copied: what is not video in the output
    weighed the same in the source, whose video part is found by difference
    (the source's own probe is gone once the file has been replaced).
    """
    pixels = (width or 0) * (height or 0) * (fps or 0.0) * (duration_s or 0.0)
    if pixels <= 0 or not size_src or not size_out or not out_video_bps or out_video_bps <= 0:
        return None
    out_video = out_video_bps * (duration_s or 0.0) / 8.0
    src_video = size_src - max(0.0, size_out - out_video)
    # A video heavier than its own file is a wrong probe, not a measurement.
    if out_video <= 0 or out_video > size_out * 1.02 or src_video <= 0:
        return None
    return src_video * 8.0 / pixels, out_video * 8.0 / pixels


def _row(content_type: str, film: bool, overhead: float, src_codec: str = "") -> list[float]:
    # The source codec is deliberately not a term: HEVC sources range from an
    # 8 % gain (x265 web releases) to 84 % (HEVC Blu-ray anime), a global term
    # fitted on a few series cut the estimate of every HEVC file in the library
    # by 90 %. It only splits the seasons (season_key); the gain check during
    # the encode catches the first episode of a weak season.
    del src_codec
    return [1.0, math.log(overhead), 1.0 if content_type == "animation" else 0.0,
            1.0 if film else 0.0]


@dataclass(slots=True)
class CompressModel:
    coef: list[float]
    samples: int
    group_gap: dict[str, float] = field(default_factory=dict)
    sub_gap: dict[str, float] = field(default_factory=dict)

    def video_bpp(self, *, codec: Codec, crf: int, content_type: str, film: bool,
                  group: str, target: float, src_bpp: float, src_codec: str = "",
                  sub: str = "") -> float:
        """Expected video bpp of the encode (never below the table's expectation,
        never above the source)."""
        expected = target * expected_bpp_scale(codec, crf)
        if target <= 0 or src_bpp <= 0:
            return expected
        log_ratio = sum(c * x for c, x in zip(
            self.coef, _row(content_type, film, src_bpp / target, src_codec), strict=True))
        log_ratio += self.gap(group, sub, src_codec)
        return min(src_bpp, expected * math.exp(max(0.0, log_ratio)))

    def gap(self, group: str, sub: str, src_codec: str) -> float:
        """Correction of a file's series: its season from the same source codec
        first, then the series' encodes from that codec. Samples of unknown
        codec (stored before it was recorded) stand in for any codec, but a
        series' x265 season never speaks for its h264 ones."""
        codec = (src_codec or "").lower()
        if sub:
            base = sub.rsplit("|", 1)[0]
            for key in (f"{base}|{codec}", f"{base}|"):
                if key in self.sub_gap:
                    return self.sub_gap[key]
        if group:
            for key in (f"{group}|{codec}", f"{group}|"):
                if key in self.group_gap:
                    return self.group_gap[key]
        return 0.0


def fit_compress(samples: Iterable[CompressSample],
                 target_of: Callable[[CompressSample], float]) -> CompressModel | None:
    """Fit the model (None until enough encodes). ``target_of`` gives the
    table's bpp for a sample (the table is a user setting)."""
    pts: list[tuple[CompressSample, list[float], float]] = []
    for s in list(samples)[-_KEEP:]:
        target = target_of(s)
        try:
            scale = expected_bpp_scale(Codec(s.codec), s.crf)
        except ValueError:
            continue
        if target > 0 and s.src_bpp > 0 and 0 < s.out_bpp <= s.src_bpp * 1.05 and scale > 0:
            pts.append((s, _row(s.content_type, s.film, s.src_bpp / target, s.src_codec),
                        math.log(s.out_bpp / (target * scale))))
    if len(pts) < FIT_MIN:
        return None
    xs, ys = [p[1] for p in pts], [p[2] for p in pts]
    coef = ridge(xs, ys)
    # A heavier source never gives a lighter encode, and an encode does not
    # grow faster than its source.
    if coef is not None and not 0.0 <= coef[1] <= 1.0:
        coef = ridge(xs, ys, {1: min(1.0, max(0.0, coef[1]))})
    if coef is None:
        return None
    model = CompressModel(coef, len(pts))
    gaps: dict[str, list[float]] = {}
    subs: dict[str, list[float]] = {}
    for s, x, y in pts:
        res = y - sum(c * v for c, v in zip(coef, x, strict=True))
        if s.group:
            gaps.setdefault(f"{s.group}|{(s.src_codec or '').lower()}", []).append(res)
        if s.sub:
            subs.setdefault(s.sub, []).append(res)
    for table, out, cap, shrink in ((gaps, model.group_gap, _GROUP_MAX, _GROUP_SHRINK),
                                    (subs, model.sub_gap, _SUB_MAX, _SUB_SHRINK)):
        for g, r in table.items():
            gap = statistics.fmean(r) * len(r) / (len(r) + shrink)
            out[g] = min(cap, max(-cap, gap))
    return model
