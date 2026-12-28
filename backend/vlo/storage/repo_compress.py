"""Measured compression of finished encodes (one row per job), for size estimates."""

from __future__ import annotations

from ..scoring.compress import CompressSample
from .db import Database

KEEP = 500  # older rows are pruned


class CompressStatsRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, job_id: int, s: CompressSample, now: float) -> None:
        """Store the measurement of ``job_id`` (a job validated twice keeps one row)."""
        with self._db.lock:
            self._db.conn.execute(
                "INSERT OR REPLACE INTO compress_stat (job_id, created_at, codec, crf, "
                "content_type, film, grp, height, hdr, src_bpp, out_bpp, src_codec, sub) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, now, s.codec, s.crf, s.content_type, int(s.film), s.group, s.height,
                 int(s.hdr), s.src_bpp, s.out_bpp, s.src_codec, s.sub),
            )
            self._db.conn.execute(
                "DELETE FROM compress_stat WHERE id <= (SELECT MAX(id) FROM compress_stat) - ?",
                (KEEP,),
            )
            self._db.conn.commit()

    def version(self) -> tuple[int, int]:
        """Changes whenever a sample is added (cache key for the fitted model)."""
        with self._db.lock:
            r = self._db.conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS m FROM compress_stat").fetchone()
        return r["n"], r["m"]

    def all(self) -> list[CompressSample]:
        """Every sample, oldest first."""
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT codec, crf, content_type, film, grp, height, hdr, src_bpp, out_bpp, "
                "src_codec, sub FROM compress_stat ORDER BY created_at, id"
            ).fetchall()
        return [CompressSample(r["codec"], r["crf"], r["content_type"], bool(r["film"]),
                               r["grp"] or "", r["height"], bool(r["hdr"]), r["src_bpp"],
                               r["out_bpp"], r["src_codec"] or "", r["sub"] or "")
                for r in rows]
