"""Internal domain models (plain dataclasses, no I/O).

API request/response models live in ``vlo.api`` as pydantic models; these
dataclasses are the in-process representation used by scan/probe/scoring/jobs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .enums import Codec, JobState, MediaKind

# A cut-short file is only refused when its video stops this much before the
# announced duration (both must hold); the 21 cut files of the library miss
# 1.5 to 100 minutes, the duration check after an encode allows 0.5 %.
TRUNCATED_MIN_S = 10.0
TRUNCATED_RATIO = 0.01


@dataclass(slots=True)
class AudioTrack:
    index: int
    codec: str
    channels: int | None = None
    channel_layout: str | None = None
    language: str | None = None
    title: str | None = None
    bitrate_bps: int | None = None
    profile: str | None = None  # ffprobe profile, e.g. "DTS-HD MA" (lossless) vs "DTS"


@dataclass(slots=True)
class SubTrack:
    index: int
    codec: str  # ffprobe codec_name: pgs/dvd_subtitle/ass/subrip/mov_text...
    language: str | None = None
    title: str | None = None
    forced: bool = False
    default: bool = False


@dataclass(slots=True)
class ProbeResult:
    """Normalised output of ffprobe for a single media file."""

    path: str
    size_bytes: int
    duration_s: float
    width: int
    height: int
    fps: float
    vcodec: str
    pix_fmt: str | None
    is_hdr: bool
    is_dolby_vision: bool
    video_bitrate_bps: int
    overall_bitrate_bps: int
    audio: list[AudioTrack] = field(default_factory=list)
    subs: list[SubTrack] = field(default_factory=list)
    n_chapters: int = 0
    video_language: str | None = None
    # Colour metadata, preserved on re-encode (especially for HDR10).
    color_primaries: str | None = None
    color_transfer: str | None = None
    color_space: str | None = None
    raw_json: str = ""  # serialised audio/sub streams, for replaying the mapping
    # HDR10+ dynamic metadata (per-scene tone mapping). None = not looked for yet:
    # it only shows on decoded frames, which older scans did not read.
    is_hdr10_plus: bool | None = None
    # Where the video stops when the file is cut short (interrupted download).
    # None = not looked at (rows scanned before this check), negative = complete
    # or unknown.
    content_end_s: float | None = None

    @property
    def is_truncated(self) -> bool:
        """The file stops well before the duration its header announces
        (interrupted download): an encode would come out cut short too."""
        end = self.content_end_s
        if end is None or end < 0 or self.duration_s <= 0:
            return False
        return self.duration_s - end > max(TRUNCATED_MIN_S, TRUNCATED_RATIO * self.duration_s)

    @property
    def n_audio(self) -> int:
        return len(self.audio)

    @property
    def n_subs(self) -> int:
        return len(self.subs)


@dataclass(slots=True)
class Classification:
    """How a file was classified (movie vs episode of a series)."""

    kind: MediaKind
    title: str | None = None
    year: int | None = None
    series_slug: str | None = None
    series_title: str | None = None
    season: int | None = None
    episode: int | None = None
    # Content type for scoring (live_action vs animation) and its provenance.
    content_type: str = "live_action"
    is_anime: bool = False
    content_source: str | None = None  # tmdb | keyword | manual | default


@dataclass(slots=True)
class ScoreResult:
    """Output of the scoring engine for a single candidate."""

    bpp_real: float
    bpp_target: float
    overhead_ratio: float
    est_out_bytes: int
    est_gain_bytes: int
    score: float
    excluded_reason: str | None = None

    @property
    def is_candidate(self) -> bool:
        return self.excluded_reason is None


# Reasons shown for a user exclusion (French: translated on display).
USER_EXCLUSION_REASONS = {
    "manual": "exclu manuellement",
    "no_gain": "aucun gain au dernier encodage",
}


@dataclass(slots=True)
class MediaFile:
    """A scanned, probed, classified and scored library entry."""

    id: int | None
    path: str
    size_bytes: int
    mtime: float
    probe: ProbeResult | None = None
    classification: Classification | None = None
    score: ScoreResult | None = None
    reencoded_at: float | None = None  # set once this app has re-encoded the file
    # Taken out of the proposals by the user ("manual") or after an encode that
    # saved nothing ("no_gain"); survives rescans, undone with "réinclure".
    user_excluded: str | None = None

    @property
    def excluded_reason(self) -> str | None:
        """Why the file is not proposed (user exclusion first, then scoring)."""
        if self.user_excluded:
            return USER_EXCLUSION_REASONS.get(self.user_excluded, USER_EXCLUSION_REASONS["manual"])
        return self.score.excluded_reason if self.score else None

    @property
    def is_candidate(self) -> bool:
        """Proposed for re-encode: not excluded, not already re-encoded."""
        return self.excluded_reason is None and self.reencoded_at is None


@dataclass(slots=True)
class EncodeProfile:
    """A named quality preset, with per-codec CRF/preset/floor settings."""

    name: str
    crf_x265: int
    crf_av1: int
    preset_x265: str
    preset_av1: int
    floor_x265: float
    floor_av1: float
    x265_params: str = ""
    svtav1_params: str = ""

    def crf_for(self, codec: Codec) -> int:
        return self.crf_x265 if codec is Codec.X265 else self.crf_av1

    def floor_for(self, codec: Codec) -> float:
        return self.floor_x265 if codec is Codec.X265 else self.floor_av1


@dataclass(slots=True)
class Job:
    """A re-encode job (one per media file)."""

    id: int | None
    media_file_id: int | None
    source_path: str
    codec: Codec
    profile_name: str
    crf: int
    preset: str
    eight_bit: bool = False  # encode video 8-bit instead of the default 10-bit (per-job)
    # Stop the encode a few minutes in when it would save too little
    # (jobs/gaincheck.py). Off when the user asked to encode anyway.
    gain_check: bool = True
    state: JobState = JobState.QUEUED
    progress: float = 0.0
    speed: str | None = None
    eta_s: float | None = None
    batch_id: str | None = None
    work_dir: str | None = None
    out_path_local: str | None = None
    size_src_bytes: int | None = None
    # Source fingerprint taken when it was copied in: the replace step refuses to
    # run if the original changed since (e.g. Radarr/Sonarr upgraded it).
    src_mtime_ns: int | None = None
    size_out_bytes: int | None = None
    gain_bytes: int | None = None
    validation_json: str | None = None
    error_message: str | None = None
    created_at: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
