"""Encode time estimates (pure, no I/O).

The cost of a file is its amount of picture: ``pixels^0.85 × fps × duration``
("work units"). A 2-hour film costs 5× a 24-min episode, a 60 fps file more
than a 24 fps one, a 4K film ~3.2× a 1080p one of the same length (encoders
are more efficient per pixel on big frames, hence the exponent). Each finished
encode is measured as

    rate = units / active_seconds

- ``active_seconds`` excludes pauses (a paused encode does not count);
- ``concurrency`` (average number of encodes running alongside) is stored with
  it: two parallel x265 encodes are each a bit slower than one alone, but far
  from twice as slow. Samples taken at the current parallel setting are
  preferred; others are scaled by ``(their concurrency / now) ** PARALLEL_ALPHA``.

Rates are kept per codec / profile / content type / resolution, because the
preset, the CRF and the picture (animation vs grainy live action) all change
the speed. The most specific level with enough samples wins; before any
measurement a rough default is used and the estimate is flagged ``approx``.

The source's bitrate matters as much as its type: a 25 Mb/s Blu-ray remux
encodes about twice slower than a 9 Mb/s episode of the same size and length
(more detail and grain to analyse), whatever its content type. A source lighter
than anything measured is not assumed faster: only slowdowns are extrapolated. Each sample
therefore keeps the source's bits per pixel, and a sample's speed is scaled to
the file being estimated: ``speed ∝ bpp ** beta`` (``beta`` < 0, fitted on this
machine's own encodes once they cover different bitrates).

A batch's duration is simulated on the encode slots in queue order (each file
goes to the first slot that frees up), which handles files of very different
lengths better than "total ÷ slots".
"""

from __future__ import annotations

import heapq
import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# x265 preset speed relative to "slow" (rough, for fallbacks only).
_X265_PRESET_MULT = {
    "ultrafast": 10.0, "superfast": 8.0, "veryfast": 5.0, "faster": 3.5, "fast": 2.5,
    "medium": 1.8, "slow": 1.0, "slower": 0.45, "veryslow": 0.2, "placebo": 0.08,
}
PIXEL_EXP = 0.85
# Per-encode speed (work units/s) of one encode alone on a typical recent
# desktop CPU, used only until the first encodes have been measured.
_U1080 = (1920 * 1080) ** PIXEL_EXP
_DEFAULT_X265_SLOW = 12 * _U1080    # ~12 fps at 1080p
_DEFAULT_SVTAV1_P6 = 40 * _U1080    # ~40 fps at 1080p
# How much one encode slows down when n run together: speed ∝ n ** -ALPHA
# (0 = no slowdown, 1 = the CPU is shared evenly). Measured ~0.2 for x265 1080p
# on 16 cores; 0.5 is a safe middle when nothing is measured at this setting.
PARALLEL_ALPHA = 0.5
_SVT_STEP = 1.45            # each SVT-AV1 preset step is roughly this much faster

MIN_SAMPLES = 3     # a level needs this many samples to be trusted on its own
RECENT = 15         # median over the most recent samples (the machine may change)

# speed ∝ source_bpp ** beta. Measured -0.58 for x265 slow at 1080p (episodes at
# 0.17 bpp vs remuxes at 0.5-0.65); the default is a bit more careful.
BPP_BETA_DEFAULT = -0.5
BPP_BETA_RANGE = (-0.9, -0.15)
_BPP_FIT_MIN = 6          # samples needed to fit beta...
_BPP_FIT_SPREAD = 1.5     # ...with bitrates spread by at least this factor
_BPP_SCALE_MAX = 6.0      # never extrapolate further than this ratio


@dataclass(slots=True)
class Sample:
    codec: str
    profile: str
    preset: str
    content_type: str
    height: int
    units: float        # pixel-frames encoded
    active_s: float     # encoding time, pauses excluded
    concurrency: float  # average number of encodes running alongside (>= 1)
    bpp: float = 0.0    # source bits per pixel (0 = unknown, older samples)

    @property
    def rate(self) -> float:
        return self.units / self.active_s

    def rate_at(self, parallel: int) -> float:
        """This sample's speed scaled to ``parallel`` encodes running together."""
        return self.rate * (max(1.0, self.concurrency) / max(1, parallel)) ** PARALLEL_ALPHA


@dataclass(slots=True)
class Rate:
    value: float       # work units per second for ONE encode, at the given parallelism
    approx: bool       # True: no measurement for this kind of encode yet
    samples: int


def work_units(width: int | None, height: int | None, fps: float | None,
               duration_s: float | None) -> float:
    w, h = width or 0, height or 0
    f = fps if fps and 0 < fps < 300 else 24.0
    d = duration_s or 0.0
    return float(w * h) ** PIXEL_EXP * f * d


def source_bpp(size_bytes: int | None, width: int | None, height: int | None,
               fps: float | None, duration_s: float | None) -> float:
    """Bits per pixel of a source file (whole file size: known for every job,
    even after the original was replaced). 0 when it cannot be computed."""
    f = fps if fps and 0 < fps < 300 else 24.0
    pixels = (width or 0) * (height or 0) * f * (duration_s or 0.0)
    return (size_bytes or 0) * 8.0 / pixels if pixels > 0 else 0.0


def height_bucket(height: int | None) -> str:
    h = height or 0
    if h <= 576:
        return "sd"
    if h <= 800:
        return "720"
    if h <= 1300:
        return "1080"
    return "2160"


def _preset_mult(codec: str, preset: str) -> float:
    if codec == "SVTAV1":
        try:
            return _SVT_STEP ** (int(preset) - 6)
        except (TypeError, ValueError):
            return 1.0
    return _X265_PRESET_MULT.get(str(preset).lower(), 1.0)


def default_rate(codec: str, preset: str, parallel: int = 1) -> float:
    base = _DEFAULT_SVTAV1_P6 if codec == "SVTAV1" else _DEFAULT_X265_SLOW
    return base * _preset_mult(codec, preset) * max(1, parallel) ** -PARALLEL_ALPHA


def _same_parallel(s: Sample, parallel: int) -> bool:
    return abs(max(1.0, s.concurrency) - max(1, parallel)) < 0.5


def _level_points(level: Sequence[Sample], parallel: int,
                  need: int) -> list[tuple[float, float]] | None:
    """(speed, source bpp) of a level's recent samples: those taken at this
    parallelism if there are enough of them, else every sample scaled to it."""
    recent = list(level)[-RECENT:]
    exact = [(s.rate, s.bpp) for s in recent if _same_parallel(s, parallel)]
    if len(exact) >= need:
        return exact
    if len(recent) >= need:
        return [(s.rate_at(parallel), s.bpp) for s in recent]
    return None


def fit_bpp_beta(samples: Sequence[Sample]) -> float:
    """Exponent of ``speed ∝ bpp ** beta`` measured on this machine.

    Samples are compared inside their own kind (profile, preset, resolution):
    a faster preset must not be mistaken for an effect of the bitrate. Falls
    back to the default until enough encodes of different bitrates exist.
    """
    groups: dict[tuple, list[tuple[float, float]]] = {}
    for s in samples:
        if s.bpp > 0 and s.active_s > 0 and s.units > 0:
            groups.setdefault((s.profile, s.preset, height_bucket(s.height)), []).append(
                (math.log(s.bpp), math.log(s.rate_at(1))))
    sxx = sxy = 0.0
    n = 0
    spread = 1.0
    for pts in groups.values():
        if len(pts) < 2:
            continue
        mx = sum(x for x, _ in pts) / len(pts)
        my = sum(y for _, y in pts) / len(pts)
        sxx += sum((x - mx) ** 2 for x, _ in pts)
        sxy += sum((x - mx) * (y - my) for x, y in pts)
        n += len(pts)
        xs = [x for x, _ in pts]
        spread = max(spread, math.exp(max(xs) - min(xs)))
    if n < _BPP_FIT_MIN or spread < _BPP_FIT_SPREAD or sxx <= 0:
        return BPP_BETA_DEFAULT
    return min(BPP_BETA_RANGE[1], max(BPP_BETA_RANGE[0], sxy / sxx))


@dataclass(slots=True)
class RateModel:
    """Speed of one kind of encode, as (speed, source bpp) measurements: the
    speed for a given file is their median once each is scaled to its bitrate."""

    points: list[tuple[float, float]]
    beta: float
    approx: bool
    samples: int
    # Lightest source ever measured: below it nothing proves an encode gets
    # faster, so a lighter file is timed like that one (estimates must not be
    # optimistic: slower is extrapolated, faster is not).
    bpp_floor: float = 0.0

    def rate(self, bpp: float | None = None) -> Rate:
        if bpp and bpp > 0:
            bpp = max(bpp, self.bpp_floor)
            lo, hi = 1.0 / _BPP_SCALE_MAX, _BPP_SCALE_MAX
            values = [r * min(hi, max(lo, bpp / b)) ** self.beta if b > 0 else r
                      for r, b in self.points]
        else:
            values = [r for r, _ in self.points]
        return Rate(statistics.median(values), self.approx, self.samples)


def pick_model(samples: Iterable[Sample], *, codec: str, profile: str, preset: str,
               content_type: str, height: int | None, parallel: int = 1) -> RateModel:
    """Measurements to use for one kind of encode with ``parallel`` encodes
    running (``samples`` oldest first)."""
    same_codec = [s for s in samples if s.codec == codec and s.active_s > 0 and s.units > 0]
    beta = fit_bpp_beta(same_codec)
    floor = min((s.bpp for s in same_codec if s.bpp > 0), default=0.0)
    b = height_bucket(height)
    levels = [
        [s for s in same_codec if s.profile == profile and s.content_type == content_type
         and height_bucket(s.height) == b],
        [s for s in same_codec if s.profile == profile and height_bucket(s.height) == b],
        [s for s in same_codec if s.preset == preset and height_bucket(s.height) == b],
        [s for s in same_codec if s.preset == preset],
    ]
    for need in (MIN_SAMPLES, 1):
        for level in levels:
            points = _level_points(level, parallel, need)
            if points is not None:
                return RateModel(points, beta, False, len(level), floor)
    if same_codec:  # other presets measured on this machine: scale them
        mult = _preset_mult(codec, preset)
        scaled = [(s.rate_at(parallel) * mult / _preset_mult(codec, s.preset), s.bpp)
                  for s in same_codec[-RECENT:]]
        return RateModel(scaled, beta, True, len(same_codec), floor)
    return RateModel([(default_rate(codec, preset, parallel), 0.0)], beta, approx=True, samples=0)


def pick_rate(samples: Iterable[Sample], *, codec: str, profile: str, preset: str,
              content_type: str, height: int | None, parallel: int = 1,
              bpp: float | None = None) -> Rate:
    """Speed of one encode of this kind (and of this source bitrate, when
    ``bpp`` is given) with ``parallel`` encodes running."""
    return pick_model(samples, codec=codec, profile=profile, preset=preset,
                      content_type=content_type, height=height, parallel=parallel).rate(bpp)


def file_seconds(units: float, rate: Rate) -> float:
    """Encode time of one file at ``rate`` (already for the right parallelism)."""
    if units <= 0 or rate.value <= 0:
        return 0.0
    return units / rate.value


def remaining_live(model_s: float, progress: float, active_s: float) -> float:
    """Remaining time of a running encode: the model at the start, then more and
    more what this file actually does (its speed so far, pauses excluded)."""
    p = min(max(progress, 0.0), 1.0)
    model_left = model_s * (1.0 - p)
    if p <= 0.01 or active_s <= 0:
        return model_left
    observed_left = active_s * (1.0 - p) / p
    w = min(1.0, p / 0.15)
    return (1.0 - w) * model_left + w * observed_left


def schedule(running: Sequence[float], waiting: Sequence[float], parallel: int) -> tuple[
        list[float], list[float]]:
    """End time (from now) of each running and waiting job on ``parallel`` slots.

    ``running`` = remaining seconds of the encodes in progress (they hold a slot);
    ``waiting`` = durations of the next jobs, in queue order.
    """
    n = max(1, parallel, len(running))
    slots = [0.0] * n
    run_end = []
    for i, r in enumerate(running):
        slots[i] = max(0.0, r)
        run_end.append(slots[i])
    heapq.heapify(slots)
    wait_end = []
    for d in waiting:
        start = heapq.heappop(slots)
        end = start + max(0.0, d)
        wait_end.append(end)
        heapq.heappush(slots, end)
    return run_end, wait_end
