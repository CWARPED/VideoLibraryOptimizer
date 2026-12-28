"""Measured encode speeds (one row per finished encode), for time estimates."""

from __future__ import annotations

from ..jobs.estimate import Sample
from .db import Database

KEEP = 500  # older rows are pruned


class EncodeStatsRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, s: Sample, now: float) -> None:
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO encode_stat (created_at, codec, profile, preset, content_type, "
                "height, units, active_s, concurrency, src_bpp, film, grp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (now, s.codec, s.profile, s.preset, s.content_type, s.height,
                 s.units, s.active_s, s.concurrency, s.bpp, s.film, s.group),
            )
            self._db.conn.execute(
                "DELETE FROM encode_stat WHERE id <= (SELECT MAX(id) FROM encode_stat) - ?",
                (KEEP,),
            )
            self._db.conn.commit()

    def all(self) -> list[Sample]:
        """Every sample, oldest first."""
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT codec, profile, preset, content_type, height, units, active_s, "
                "concurrency, src_bpp, film, grp FROM encode_stat ORDER BY id"
            ).fetchall()
        return [Sample(r["codec"], r["profile"], r["preset"], r["content_type"],
                       r["height"], r["units"], r["active_s"], r["concurrency"],
                       r["src_bpp"] or 0.0, r["film"], r["grp"] or "") for r in rows]
