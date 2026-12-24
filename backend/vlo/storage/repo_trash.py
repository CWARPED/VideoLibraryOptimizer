"""Trash journal: originals moved aside by a replacement.

Each replacement writes a row *before* touching the original (``pending``), so
a crash at any point can be reconciled at startup. A row then becomes ``done``
(the original sits in the trash and can be restored), and finally ``restored``
or ``purged``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .db import Database

PENDING = "pending"
DONE = "done"
RESTORED = "restored"
PURGED = "purged"


@dataclass(slots=True)
class TrashEntry:
    id: int
    job_id: int | None
    media_file_id: int | None
    original_path: str
    trash_path: str
    final_path: str
    size_bytes: int
    status: str
    created_at: float
    closed_at: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "job_id": self.job_id, "original_path": self.original_path,
            "trash_path": self.trash_path, "final_path": self.final_path,
            "size_bytes": self.size_bytes, "status": self.status, "created_at": self.created_at,
        }


class TrashRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add_pending(
        self, *, job_id: int | None, media_file_id: int | None, original_path: str,
        trash_path: str, final_path: str, size_bytes: int, now: float,
    ) -> int:
        with self._db.lock:
            cur = self._db.conn.execute(
                "INSERT INTO trash (job_id, media_file_id, original_path, trash_path, final_path,"
                " size_bytes, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, media_file_id, original_path, trash_path, final_path,
                 size_bytes, PENDING, now),
            )
            self._db.conn.commit()
            return int(cur.lastrowid)

    def set_status(self, entry_id: int, status: str, now: float | None = None) -> None:
        with self._db.lock:
            self._db.conn.execute(
                "UPDATE trash SET status = ?, closed_at = COALESCE(?, closed_at) WHERE id = ?",
                (status, now if status in (RESTORED, PURGED) else None, entry_id),
            )
            self._db.conn.commit()

    def delete(self, entry_id: int) -> None:
        with self._db.lock:
            self._db.conn.execute("DELETE FROM trash WHERE id = ?", (entry_id,))
            self._db.conn.commit()

    def get(self, entry_id: int) -> TrashEntry | None:
        with self._db.lock:
            row = self._db.conn.execute("SELECT * FROM trash WHERE id = ?", (entry_id,)).fetchone()
        return _row(row) if row else None

    def latest_for_job(self, job_id: int) -> TrashEntry | None:
        with self._db.lock:
            row = self._db.conn.execute(
                "SELECT * FROM trash WHERE job_id = ? ORDER BY id DESC LIMIT 1", (job_id,)
            ).fetchone()
        return _row(row) if row else None

    def list(self, status: str) -> list[TrashEntry]:
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT * FROM trash WHERE status = ? ORDER BY created_at", (status,)
            ).fetchall()
        return [_row(r) for r in rows]

    def restorable_job_ids(self) -> set[int]:
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT job_id FROM trash WHERE status = ? AND job_id IS NOT NULL", (DONE,)
            ).fetchall()
        return {r["job_id"] for r in rows}


def _row(r: Any) -> TrashEntry:
    return TrashEntry(
        id=r["id"], job_id=r["job_id"], media_file_id=r["media_file_id"],
        original_path=r["original_path"], trash_path=r["trash_path"],
        final_path=r["final_path"], size_bytes=r["size_bytes"] or 0, status=r["status"],
        created_at=r["created_at"], closed_at=r["closed_at"],
    )
