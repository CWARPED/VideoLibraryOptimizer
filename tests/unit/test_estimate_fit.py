"""Fitted speed model: one fit per codec once enough encodes are measured."""

from __future__ import annotations

import pytest

from vlo.jobs.estimate import FIT_MIN, PIXEL_EXP, Estimator, Sample, fit_speed
from vlo.storage.db import Database
from vlo.storage.repo_stats import EncodeStatsRepo

U1080 = (1920 * 1080) ** PIXEL_EXP * 24.0
KW = {"codec": "X265", "profile": "Light", "preset": "slow", "content_type": "animation", "height": 1080}


def _s(speed, *, conc=1.0, bpp=0.2, film=0, group="", ct="animation", profile="Light",
       h=1080, length=1200):
    """An encode running at ``speed`` × real time (1080p24)."""
    return Sample("X265", profile, "slow", ct, h, U1080 * length, length / speed,
                  conc, bpp, film, group)


def _library():
    # Episodes alone and by three (each 40 % slower), light and heavy sources,
    # and CGI films twice slower than cartoons of the same bitrate.
    out = []
    for bpp, base in ((0.15, 1.0), (0.3, 0.8), (0.6, 0.6)):
        out += [_s(base, bpp=bpp), _s(base * 0.6, bpp=bpp, conc=3.0)]
        out += [_s(base * 0.5, bpp=bpp, film=1, length=6000),
                _s(base * 0.3, bpp=bpp, film=1, length=6000, conc=3.0)]
    return out


def test_no_fit_before_enough_encodes_then_levels_are_used():
    few = _library()[:FIT_MIN - 1]
    assert fit_speed(few, "X265") is None
    assert Estimator(few).rate(parallel=1, bpp=0.15, **KW).value > 0
    assert fit_speed(_library(), "SVTAV1") is None


def test_fit_learns_parallelism_bitrate_and_films():
    e = Estimator(_library())
    alone = e.rate(parallel=1, bpp=0.3, **KW).value
    assert alone == pytest.approx(0.8 * U1080, rel=0.12)
    assert e.rate(parallel=3, bpp=0.3, **KW).value == pytest.approx(0.6 * alone, rel=0.1)
    assert e.rate(parallel=1, bpp=0.3, film=True, **KW).value == pytest.approx(0.5 * alone, rel=0.1)
    assert e.rate(parallel=1, bpp=0.6, **KW).value < alone


def test_never_faster_than_what_was_measured():
    m = fit_speed(_library(), "X265")
    kw = {"profile": "Light", "content_type": "animation", "height": 1080, "film": False}
    # A lighter source than any measured one is timed like the lightest.
    assert m.rate(bpp=0.02, parallel=1, **kw).value == m.rate(bpp=0.15, parallel=1, **kw).value
    # More encodes together than ever measured: slower, and never faster than 3.
    assert m.rate(bpp=0.3, parallel=6, **kw).value < m.rate(bpp=0.3, parallel=3, **kw).value
    # A much bigger picture than anything measured is flagged approximate.
    assert m.rate(bpp=0.3, parallel=1, **{**kw, "height": 2160}).approx
    assert not m.rate(bpp=0.3, parallel=1, **kw).approx
    # A profile never measured goes back to the level-based estimate.
    assert m.rate(bpp=0.3, parallel=1, **{**kw, "profile": "Archive"}) is None


def test_parallel_slowdown_stays_physical():
    # Noisy data pretending 3 encodes together are each faster: not believed.
    odd = [_s(1.0), _s(1.4, conc=3.0)] * 8
    m = fit_speed(odd, "X265")
    kw = {"profile": "Light", "content_type": "animation", "height": 1080, "film": False, "bpp": 0.2}
    assert m.rate(parallel=3, **kw).value <= m.rate(parallel=1, **kw).value


def test_a_series_own_speed_is_applied_to_its_next_episodes():
    slow = [_s(0.5, group="mob-psycho-100") for _ in range(3)]   # twice slower than its kind
    e = Estimator(_library() * 4 + slow)
    usual = e.rate(parallel=1, bpp=0.2, **KW).value
    same = e.rate(parallel=1, bpp=0.2, group="mob-psycho-100", **KW).value
    assert same == pytest.approx(0.5 * U1080, rel=0.2)
    assert same < 0.75 * usual
    assert e.rate(parallel=1, bpp=0.2, group="another", **KW).value == usual


def test_samples_keep_film_and_series_and_old_ones_are_backfilled(tmp_path):
    path = tmp_path / "v.db"
    db = Database(path)
    repo = EncodeStatsRepo(db)
    repo.add(_s(1.0, film=1), 1.0)
    repo.add(_s(1.0, group="futurama"), 2.0)
    assert [(s.film, s.group) for s in repo.all()] == [(1, ""), (0, "futurama")]

    # A pre-v8 database: samples without kind, matched to the library through
    # the amount of picture encoded.
    from vlo.jobs.estimate import work_units
    con = db.conn
    con.execute("UPDATE encode_stat SET film = -1, grp = ''")
    con.execute("UPDATE encode_stat SET units = ? WHERE id = 1", (work_units(1920, 800, 24, 6000),))
    con.execute("UPDATE encode_stat SET height = 800 WHERE id = 1")
    con.execute("UPDATE encode_stat SET units = ? WHERE id = 2", (work_units(1920, 1080, 25, 1300),))
    for p, kind, slug, w, h, fps, d in (("a.mkv", "MOVIE", None, 1920, 800, 24, 6000),
                                        ("b.mkv", "EPISODE", "futurama", 1920, 1080, 25, 1300)):
        con.execute(
            "INSERT INTO media_file (path, size_bytes, mtime, kind, series_slug, width, height, "
            "fps, duration_s) VALUES (?, 1, 1, ?, ?, ?, ?, ?, ?)", (p, kind, slug, w, h, fps, d))
    con.execute("UPDATE schema_version SET version = 7")
    con.commit()
    db.close()
    db = Database(path)
    assert [(s.film, s.group) for s in EncodeStatsRepo(db).all()] == [(1, ""), (0, "futurama")]
    db.close()
