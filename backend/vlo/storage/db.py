"""SQLite connection management, schema and seed data.

A single shared connection (``check_same_thread=False``) is used behind a
re-entrant lock. SQLite in WAL mode handles the modest concurrency of a
single-user local app; all writes go through the repos in this package.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import ClassVar

SCHEMA_VERSION = 11

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS media_file (
    id                  INTEGER PRIMARY KEY,
    path                TEXT UNIQUE NOT NULL,
    size_bytes          INTEGER NOT NULL,
    mtime               REAL NOT NULL,
    kind                TEXT,
    series_slug         TEXT,
    series_title        TEXT,
    season              INTEGER,
    episode             INTEGER,
    title               TEXT,
    year                INTEGER,
    content_type        TEXT DEFAULT 'live_action',
    content_source      TEXT,
    is_anime            INTEGER DEFAULT 0,
    reencoded_at        REAL,
    duration_s          REAL,
    width               INTEGER,
    height              INTEGER,
    fps                 REAL,
    vcodec              TEXT,
    pix_fmt             TEXT,
    is_hdr              INTEGER,
    is_dolby_vision     INTEGER,
    video_bitrate_bps   INTEGER,
    overall_bitrate_bps INTEGER,
    n_audio             INTEGER,
    n_subs              INTEGER,
    probe_json          TEXT,
    probed_at           REAL,
    bpp_real            REAL,
    bpp_target          REAL,
    overhead_ratio      REAL,
    est_out_bytes       INTEGER,
    est_gain_bytes      INTEGER,
    score               REAL,
    excluded_reason     TEXT,
    updated_at          REAL
);
CREATE INDEX IF NOT EXISTS idx_media_score ON media_file(score DESC);
CREATE INDEX IF NOT EXISTS idx_media_series ON media_file(series_slug, season, episode);

CREATE TABLE IF NOT EXISTS metadata_cache (
    key          TEXT PRIMARY KEY,
    content_type TEXT NOT NULL,
    is_anime     INTEGER NOT NULL DEFAULT 0,
    genres       TEXT,
    tmdb_id      INTEGER,
    fetched_at   REAL
);

CREATE TABLE IF NOT EXISTS job (
    id              INTEGER PRIMARY KEY,
    media_file_id   INTEGER REFERENCES media_file(id),
    source_path     TEXT NOT NULL,
    codec           TEXT NOT NULL,
    profile_name    TEXT NOT NULL,
    eight_bit        INTEGER NOT NULL DEFAULT 0,
    crf             INTEGER NOT NULL,
    preset          TEXT NOT NULL,
    state           TEXT NOT NULL,
    progress        REAL DEFAULT 0,
    speed           TEXT,
    eta_s           REAL,
    batch_id        TEXT,
    work_dir        TEXT,
    out_path_local  TEXT,
    size_src_bytes  INTEGER,
    size_out_bytes  INTEGER,
    gain_bytes      INTEGER,
    validation_json TEXT,
    error_message   TEXT,
    created_at      REAL,
    started_at      REAL,
    finished_at     REAL
);
CREATE INDEX IF NOT EXISTS idx_job_state ON job(state);
CREATE INDEX IF NOT EXISTS idx_job_batch ON job(batch_id);

CREATE TABLE IF NOT EXISTS reference_bpp (
    id           INTEGER PRIMARY KEY,
    height_min   INTEGER NOT NULL,
    height_max   INTEGER NOT NULL,
    bpp_target   REAL NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'live_action'
);

CREATE TABLE IF NOT EXISTS encode_profile (
    name          TEXT PRIMARY KEY,
    crf_x265      INTEGER NOT NULL,
    crf_av1       INTEGER NOT NULL,
    preset_x265   TEXT NOT NULL,
    preset_av1    INTEGER NOT NULL,
    floor_x265    REAL NOT NULL,
    floor_av1     REAL NOT NULL,
    x265_params   TEXT,
    svtav1_params TEXT
);

CREATE TABLE IF NOT EXISTS setting (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Originals moved aside by a replacement (undo + delayed deletion).
-- status: pending (move in progress) -> done (in trash) -> restored | purged
CREATE TABLE IF NOT EXISTS trash (
    id             INTEGER PRIMARY KEY,
    job_id         INTEGER,
    media_file_id  INTEGER,
    original_path  TEXT NOT NULL,
    trash_path     TEXT NOT NULL,
    final_path     TEXT NOT NULL,
    size_bytes     INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL,
    created_at     REAL NOT NULL,
    closed_at      REAL
);
CREATE INDEX IF NOT EXISTS idx_trash_job ON trash(job_id);
CREATE INDEX IF NOT EXISTS idx_trash_status ON trash(status);

-- Measured encode speeds, for time estimates (kept when jobs are cleared).
CREATE TABLE IF NOT EXISTS encode_stat (
    id            INTEGER PRIMARY KEY,
    created_at    REAL NOT NULL,
    codec         TEXT NOT NULL,
    profile       TEXT NOT NULL,
    preset        TEXT NOT NULL,
    content_type  TEXT NOT NULL,
    height        INTEGER NOT NULL,
    units         REAL NOT NULL,
    active_s      REAL NOT NULL,
    concurrency   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_encode_stat_codec ON encode_stat(codec, id);

-- Measured compression of finished encodes, for size estimates.
CREATE TABLE IF NOT EXISTS compress_stat (
    id            INTEGER PRIMARY KEY,
    job_id        INTEGER NOT NULL UNIQUE,
    created_at    REAL NOT NULL,
    codec         TEXT NOT NULL,
    crf           INTEGER NOT NULL,
    content_type  TEXT NOT NULL,
    film          INTEGER NOT NULL,
    grp           TEXT NOT NULL DEFAULT '',
    height        INTEGER NOT NULL,
    hdr           INTEGER NOT NULL DEFAULT 0,
    src_bpp       REAL NOT NULL,
    out_bpp       REAL NOT NULL
);

-- Login sessions (only a hash of the cookie token is stored).
CREATE TABLE IF NOT EXISTS auth_session (
    token_hash  TEXT PRIMARY KEY,
    created_at  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    expires_at  REAL NOT NULL,
    client      TEXT
);

CREATE TABLE IF NOT EXISTS scan_root (
    id               INTEGER PRIMARY KEY,
    path             TEXT UNIQUE NOT NULL,
    display_path     TEXT NOT NULL,
    first_scanned_at REAL NOT NULL,
    last_scanned_at  REAL NOT NULL,
    last_total       INTEGER NOT NULL DEFAULT 0
);
"""

# Default reference bits-per-pixel targets, by source height band (live action).
_DEFAULT_REFERENCE_BPP: list[tuple[int, int, float]] = [
    (0, 576, 0.060),
    (577, 800, 0.050),
    (801, 1100, 0.045),
    (1101, 1600, 0.040),
    (1601, 2200, 0.035),
    (2201, 100000, 0.030),
]

# Animation/anime compress much better -> lower targets at equal quality.
_DEFAULT_REFERENCE_BPP_ANIM: list[tuple[int, int, float]] = [
    (0, 576, 0.035),
    (577, 800, 0.028),
    (801, 1100, 0.025),
    (1101, 1600, 0.022),
    (1601, 2200, 0.020),
    (2201, 100000, 0.017),
]

_DEFAULT_X265_PARAMS = "profile=main10:aq-mode=3:psy-rd=2.0:psy-rdoq=1.0:rc-lookahead=60:bframes=6"
_DEFAULT_SVTAV1_PARAMS = "tune=0:scd=1:enable-overlays=1"

# (name, crf_x265, crf_av1, preset_x265, preset_av1, floor_x265, floor_av1)
# Ordered quality -> most compressed (lower CRF = higher quality). The floor_* columns
# are no longer used by the gain estimate (CRF drives it) and are kept at 0.0.
_DEFAULT_PROFILES: list[tuple[str, int, int, str, int, float, float]] = [
    ("Archive", 18, 24, "slow", 4, 0.0, 0.0),
    ("Light", 20, 28, "slow", 6, 0.0, 0.0),
    ("Balanced", 22, 30, "slow", 6, 0.0, 0.0),
    ("Compact", 26, 36, "slow", 6, 0.0, 0.0),
    ("Mini", 28, 42, "slow", 6, 0.0, 0.0),
    ("Extreme", 32, 46, "slow", 6, 0.0, 0.0),
]


class Database:
    """Thread-safe wrapper around a single SQLite connection."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._migrate()
        self._seed()

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    # Columns added after v1, applied idempotently to pre-existing databases.
    _ADDED_COLUMNS: ClassVar[list[tuple[str, str, str]]] = [
        ("media_file", "content_type", "TEXT DEFAULT 'live_action'"),
        ("media_file", "content_source", "TEXT"),
        ("media_file", "is_anime", "INTEGER DEFAULT 0"),
        ("media_file", "reencoded_at", "REAL"),
        ("media_file", "is_hdr10_plus", "INTEGER"),
        ("reference_bpp", "content_type", "TEXT NOT NULL DEFAULT 'live_action'"),
        ("job", "eight_bit", "INTEGER NOT NULL DEFAULT 0"),
        ("job", "src_mtime_ns", "INTEGER"),
        ("encode_stat", "src_bpp", "REAL NOT NULL DEFAULT 0"),
        ("encode_stat", "film", "INTEGER NOT NULL DEFAULT -1"),
        ("encode_stat", "grp", "TEXT NOT NULL DEFAULT ''"),
        # Set by the user (or after an encode that saved nothing): kept across scans.
        ("media_file", "user_excluded", "TEXT"),
        # Where a cut-short file stops (NULL = not looked at, < 0 = complete/unknown).
        ("media_file", "content_end_s", "REAL"),
        # Source codec and season of a size sample (scoring/compress.py).
        ("compress_stat", "src_codec", "TEXT NOT NULL DEFAULT ''"),
        ("compress_stat", "sub", "TEXT NOT NULL DEFAULT ''"),
        ("job", "gain_check", "INTEGER NOT NULL DEFAULT 1"),
    ]

    def _migrate(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA)
            for table, column, decl in self._ADDED_COLUMNS:
                if not self._has_column(table, column):
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            row = self._conn.execute("SELECT version FROM schema_version").fetchone()
            old_version = row["version"] if row is not None else 0
            self._apply_data_migrations(old_version)
            if row is None:
                self._conn.execute(
                    "INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,)
                )
            else:
                self._conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
            self._conn.commit()

    def _apply_data_migrations(self, old_version: int) -> None:
        """One-time data fixes keyed on the pre-existing schema version."""
        # v4: widen the SVT-AV1 CRF ladder so the compressed tiers actually
        # differ. AV1's CRF scale (0-63) reacts far less than x265's, so the old
        # 34/36 barely compressed more than Balanced (30). Only touch rows still
        # holding the old defaults, to preserve any user-edited profiles.
        if old_version < 4:
            self._conn.execute(
                "UPDATE encode_profile SET crf_av1 = 38 WHERE name = 'Compact' AND crf_av1 = 34"
            )
            self._conn.execute(
                "UPDATE encode_profile SET crf_av1 = 46 WHERE name = 'Mini' AND crf_av1 = 36"
            )
        # v5: CRF 46/38 proved too aggressive (visible AV1 artefacts); soften the
        # compressed tiers to still-strong but watchable values.
        if old_version < 5:
            self._conn.execute(
                "UPDATE encode_profile SET crf_av1 = 36 WHERE name = 'Compact' AND crf_av1 = 38"
            )
            self._conn.execute(
                "UPDATE encode_profile SET crf_av1 = 42 WHERE name = 'Mini' AND crf_av1 = 46"
            )

        # v7: encode speed samples now carry the source's bits per pixel (time
        # estimates depend on it). Recover it for the samples already stored:
        # a sample is matched to its job through the amount of picture encoded.
        if old_version < 7:
            self._backfill_sample_bpp()
        # v8: samples also carry film/episode and their series (fitted speed
        # model, see jobs/estimate.py).
        if old_version < 8:
            self._backfill_sample_kind()
        # v9: output sizes are learnt from finished encodes (scoring/compress.py).
        # Recover the measurements of the encodes already done and still in place.
        if old_version < 9:
            self._backfill_compress()
        # v10: a file whose encode came out bigger than the original is no
        # longer proposed (it was queued again by the simple mode).
        if old_version < 10:
            self._conn.execute(
                "UPDATE media_file SET user_excluded = 'no_gain' "
                "WHERE reencoded_at IS NULL AND user_excluded IS NULL AND id IN ("
                " SELECT media_file_id FROM job WHERE state = 'FAILED'"
                " AND error_message LIKE 'validation failed:%size_gain%')"
            )
        # v11: size samples carry their source codec and season. The source is
        # gone (replaced): its codec is read from the release name when it says.
        if old_version < 11:
            self._backfill_compress_codec()

    def _backfill_compress_codec(self) -> None:
        from ..scoring.compress import season_key
        from ..scoring.names import codec_from_name

        rows = self._conn.execute(
            "SELECT cs.id, cs.grp, j.source_path, m.season FROM compress_stat cs "
            "JOIN job j ON j.id = cs.job_id LEFT JOIN media_file m ON m.id = j.media_file_id"
        ).fetchall()
        for r in rows:
            codec = codec_from_name(r["source_path"] or "")
            self._conn.execute(
                "UPDATE compress_stat SET src_codec = ?, sub = ? WHERE id = ?",
                (codec, season_key(r["grp"] or "", r["season"], codec), r["id"]),
            )

    def _backfill_compress(self) -> None:
        from ..scoring.compress import measure

        rows = self._conn.execute(
            "SELECT j.id, j.codec, j.crf, j.size_src_bytes, j.size_out_bytes, j.finished_at, "
            "m.size_bytes, m.video_bitrate_bps, m.duration_s, m.width, m.height, m.fps, "
            "m.is_hdr, m.content_type, m.kind, m.series_slug "
            "FROM job j JOIN media_file m ON m.id = j.media_file_id "
            "WHERE j.state = 'DONE' AND j.size_out_bytes > 0 ORDER BY j.finished_at, j.id"
        ).fetchall()
        for r in rows:
            # The library row must still describe this job's output.
            if abs(r["size_bytes"] - r["size_out_bytes"]) > 0.01 * r["size_out_bytes"]:
                continue
            m = measure(size_src=r["size_src_bytes"], size_out=r["size_out_bytes"],
                        out_video_bps=r["video_bitrate_bps"], width=r["width"],
                        height=r["height"], fps=r["fps"], duration_s=r["duration_s"])
            if m is None:
                continue
            film = r["kind"] == "MOVIE"
            self._conn.execute(
                "INSERT OR IGNORE INTO compress_stat (job_id, created_at, codec, crf, "
                "content_type, film, grp, height, hdr, src_bpp, out_bpp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["id"], r["finished_at"] or 0.0, r["codec"], r["crf"],
                 r["content_type"] or "live_action", int(film),
                 "" if film else (r["series_slug"] or ""), r["height"] or 0,
                 int(bool(r["is_hdr"])), m[0], m[1]),
            )

    def _backfill_sample_kind(self) -> None:
        """Film/episode and series of the samples stored before v8, found
        through the amount of picture encoded (unchanged by a re-encode)."""
        from ..jobs.estimate import work_units

        media = [
            (work_units(r["width"], r["height"], r["fps"], r["duration_s"]), r)
            for r in self._conn.execute(
                "SELECT kind, series_slug, title, width, height, fps, duration_s, reencoded_at "
                "FROM media_file WHERE duration_s > 0 AND kind IN ('MOVIE', 'EPISODE')"
            ).fetchall()
        ]
        for row in self._conn.execute(
            "SELECT id, units, height, created_at FROM encode_stat WHERE film < 0"
        ).fetchall():
            near = [m for u, m in media if m["height"] == row["height"]
                    and abs(u - row["units"]) <= 0.004 * row["units"]]
            done = [m for m in near if m["reencoded_at"]
                    and abs(m["reencoded_at"] - row["created_at"]) < 3 * 86400]
            keys = {(m["kind"], m["series_slug"] or "") for m in done or near}
            if len(keys) == 1:      # one film, or episodes of a single series
                kind, slug = keys.pop()
                self._conn.execute(
                    "UPDATE encode_stat SET film = ?, grp = ? WHERE id = ?",
                    (1 if kind == "MOVIE" else 0, slug if kind == "EPISODE" else "", row["id"]),
                )

    def _backfill_sample_bpp(self) -> None:
        from ..jobs.estimate import source_bpp, work_units

        jobs = [
            (work_units(r["width"], r["height"], r["fps"], r["duration_s"]),
             source_bpp(r["size_src_bytes"], r["width"], r["height"], r["fps"], r["duration_s"]))
            for r in self._conn.execute(
                "SELECT j.size_src_bytes, m.width, m.height, m.fps, m.duration_s "
                "FROM job j JOIN media_file m ON m.id = j.media_file_id "
                "WHERE j.size_src_bytes > 0 AND m.duration_s > 0"
            ).fetchall()
        ]
        jobs = [(u, b) for u, b in jobs if u > 0 and b > 0]
        if not jobs:
            return
        for row in self._conn.execute(
            "SELECT id, units FROM encode_stat WHERE src_bpp = 0"
        ).fetchall():
            units, bpp = min(jobs, key=lambda j: abs(j[0] - row["units"]))
            if abs(units - row["units"]) <= 0.01 * row["units"]:
                self._conn.execute(
                    "UPDATE encode_stat SET src_bpp = ? WHERE id = ?", (bpp, row["id"])
                )

    def _has_column(self, table: str, column: str) -> bool:
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(r["name"] == column for r in rows)

    def _seed(self) -> None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT COUNT(*) AS c FROM reference_bpp WHERE content_type = 'live_action'"
            )
            if cur.fetchone()["c"] == 0:
                self._conn.executemany(
                    "INSERT INTO reference_bpp (height_min, height_max, bpp_target, content_type) "
                    "VALUES (?, ?, ?, 'live_action')",
                    _DEFAULT_REFERENCE_BPP,
                )
            cur = self._conn.execute(
                "SELECT COUNT(*) AS c FROM reference_bpp WHERE content_type = 'animation'"
            )
            if cur.fetchone()["c"] == 0:
                self._conn.executemany(
                    "INSERT INTO reference_bpp (height_min, height_max, bpp_target, content_type) "
                    "VALUES (?, ?, ?, 'animation')",
                    _DEFAULT_REFERENCE_BPP_ANIM,
                )
            # Insert any missing default profiles (adds new tiers like Compact/Mini to
            # existing databases without overwriting user-edited profiles; name is PK).
            self._conn.executemany(
                "INSERT OR IGNORE INTO encode_profile "
                "(name, crf_x265, crf_av1, preset_x265, preset_av1, floor_x265, floor_av1, "
                " x265_params, svtav1_params) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (*p, _DEFAULT_X265_PARAMS, _DEFAULT_SVTAV1_PARAMS)
                    for p in _DEFAULT_PROFILES
                ],
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
