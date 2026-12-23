"""Schema v7: samples stored before get their source bitrate back."""

from __future__ import annotations

import sqlite3

import pytest

from vlo.jobs.estimate import source_bpp, work_units
from vlo.storage.db import SCHEMA_VERSION, Database
from vlo.storage.repo_stats import EncodeStatsRepo


def test_old_samples_get_their_source_bpp(tmp_path):
    path = tmp_path / "old.db"
    Database(path).close()
    con = sqlite3.connect(path)
    con.execute("UPDATE schema_version SET version = 6")
    film = (1920, 1080, 23.976, 6160.0, 21_300_000_000)
    episode = (1920, 1080, 23.976, 1300.0, 1_400_000_000)
    for i, (w, h, fps, dur, size) in enumerate((film, episode), start=1):
        con.execute(
            "INSERT INTO media_file (id, path, size_bytes, mtime, kind, duration_s, width, "
            "height, fps) VALUES (?, ?, ?, 1, 'MOVIE', ?, ?, ?, ?)",
            (i, f"/lib/{i}.mkv", 123, dur, w, h, fps))  # size_bytes: already replaced
        con.execute(
            "INSERT INTO job (id, media_file_id, source_path, codec, profile_name, crf, preset, "
            "state, size_src_bytes, created_at) VALUES (?, ?, ?, 'X265', 'Compact', 26, 'slow', "
            "'DONE', ?, 1)", (i, i, f"/lib/{i}.mkv", size))
        con.execute(
            "INSERT INTO encode_stat (created_at, codec, profile, preset, content_type, height, "
            "units, active_s, concurrency, src_bpp) VALUES (1, 'X265', 'Compact', 'slow', "
            "'live_action', 1080, ?, 600, 1, 0)", (work_units(w, h, fps, dur) * 1.001,))
    con.execute(  # a sample whose job was deleted: left unknown, not guessed
        "INSERT INTO encode_stat (created_at, codec, profile, preset, content_type, height, "
        "units, active_s, concurrency, src_bpp) VALUES (1, 'X265', 'Compact', 'slow', "
        "'live_action', 1080, 12345, 600, 1, 0)")
    con.commit()
    con.close()

    db = Database(path)
    try:
        assert db.conn.execute("SELECT version FROM schema_version").fetchone()[0] == SCHEMA_VERSION
        got = [s.bpp for s in EncodeStatsRepo(db).all()]
    finally:
        db.close()
    assert got[0] == pytest.approx(source_bpp(film[4], *film[:4]))
    assert got[1] == pytest.approx(source_bpp(episode[4], *episode[:4]))
    assert got[0] > 3 * got[1]
    assert got[2] == 0
