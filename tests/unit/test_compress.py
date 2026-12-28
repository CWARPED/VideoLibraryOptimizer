"""Output sizes learnt from finished encodes."""

from __future__ import annotations

import pytest

from vlo.core.enums import Codec, MediaKind
from vlo.core.models import Classification, ProbeResult
from vlo.scoring.compress import FIT_MIN, CompressSample, fit_compress, measure
from vlo.scoring.score import ScoringConfig, compute_score
from vlo.storage.db import Database
from vlo.storage.repo_compress import CompressStatsRepo

TARGET = 0.045      # 1080p live action; the table says CRF 20 ends at 0.057 bpp


def _target(_s):
    return TARGET


def _s(src, out, *, film=True, group="", ct="live_action", crf=20):
    return CompressSample("X265", crf, ct, film, group, 1080, False, src, out)


def _history():
    # Heavy films keep about half their video; light episodes a quarter.
    films = [_s(b, b * 0.5) for b in (0.3, 0.4, 0.5, 0.6)] * 3
    episodes = [_s(b, b * 0.25, film=False) for b in (0.15, 0.2, 0.25)] * 3
    return films + episodes


def _bpp(model, src, *, film=True, group="", crf=20, codec=Codec.X265):
    return model.video_bpp(codec=codec, crf=crf, content_type="live_action", film=film,
                           group=group, target=TARGET, src_bpp=src)


def test_measure_finds_the_source_video_by_difference():
    # 1 h of 1080p24; 1 GB of audio copied; video 9 GB -> 3 GB.
    px = 1920 * 1080 * 24 * 3600
    src, out = measure(size_src=10_000_000_000, size_out=4_000_000_000,
                       out_video_bps=3_000_000_000 * 8 / 3600, width=1920, height=1080,
                       fps=24, duration_s=3600)
    assert src == pytest.approx(9e9 * 8 / px) and out == pytest.approx(3e9 * 8 / px)
    assert measure(size_src=0, size_out=1, out_video_bps=1, width=1, height=1, fps=1,
                   duration_s=1) is None


def test_no_model_before_enough_encodes():
    assert fit_compress(_history()[:FIT_MIN - 1], _target) is None
    assert fit_compress(_history(), _target) is not None


def test_heavy_film_keeps_its_weight_and_episodes_less():
    m = fit_compress(_history(), _target)
    assert _bpp(m, 0.5) == pytest.approx(0.25, rel=0.1)             # table alone: 0.057
    assert _bpp(m, 0.2, film=False) == pytest.approx(0.05, rel=0.15, abs=0.008)
    assert _bpp(m, 0.6) > _bpp(m, 0.3)


def test_the_model_only_raises_an_estimate():
    m = fit_compress(_history(), _target)
    table = TARGET * 2 ** (2 / 6)
    assert _bpp(m, 0.06) >= min(0.06, table)        # light source: at least the table
    assert _bpp(m, 0.03) == 0.03                    # never above the source
    # Encodes that all beat the table do not make estimates more optimistic.
    lucky = fit_compress([_s(b, 0.02) for b in (0.2, 0.3, 0.4, 0.5)] * 3, _target)
    assert _bpp(lucky, 0.4) == pytest.approx(table)


def test_other_profiles_and_codecs_follow_the_crf_rule():
    m = fit_compress(_history(), _target)
    assert _bpp(m, 0.5, crf=26) == pytest.approx(_bpp(m, 0.5) / 2)   # +6 CRF halves
    assert _bpp(m, 0.5, codec=Codec.SVTAV1, crf=28) < _bpp(m, 0.5)


def test_a_series_own_compression_is_applied_to_its_next_episodes():
    hard = [_s(0.2, 0.1, film=False, group="grainy-show")] * 3      # twice its kind
    m = fit_compress(_history() + hard, _target)
    usual = _bpp(m, 0.2, film=False)
    assert _bpp(m, 0.2, film=False, group="grainy-show") > 1.4 * usual
    assert _bpp(m, 0.2, film=False, group="other") == usual


def test_score_uses_the_model_for_the_gain():
    probe = ProbeResult(
        path="x.mkv", size_bytes=20_000_000_000, duration_s=7200.0, width=1920, height=1080,
        fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
        video_bitrate_bps=20_000_000, overall_bitrate_bps=22_000_000)
    film = Classification(kind=MediaKind.MOVIE, title="X")
    table = compute_score(probe, film, ScoringConfig(rank_codec=Codec.X265, rank_crf=20))
    learnt = compute_score(probe, film, ScoringConfig(
        rank_codec=Codec.X265, rank_crf=20, compress=fit_compress(_history(), _target)))
    assert learnt.est_gain_bytes < 0.7 * table.est_gain_bytes
    assert learnt.est_gain_bytes > 0 and learnt.excluded_reason is None
    assert learnt.overhead_ratio == table.overhead_ratio      # eligibility is unchanged
    # A kind of file the model expects nothing from stays listed, with next to no gain.
    stuck = fit_compress([_s(b, b) for b in (0.2, 0.3, 0.4, 0.5)] * 3, _target)
    none = compute_score(probe, film, ScoringConfig(rank_codec=Codec.X265, rank_crf=20,
                                                    compress=stuck))
    assert none.est_gain_bytes < 0.05 * probe.size_bytes and none.excluded_reason is None


def test_samples_are_stored_once_per_job_and_backfilled(tmp_path):
    path = tmp_path / "v.db"
    db = Database(path)
    repo = CompressStatsRepo(db)
    repo.add(7, _s(0.4, 0.2), 1.0)
    repo.add(7, _s(0.4, 0.21), 2.0)             # validated again after a restart
    assert [s.out_bpp for s in repo.all()] == [0.21]

    con = db.conn
    con.execute("DELETE FROM compress_stat")
    con.execute(
        "INSERT INTO media_file (id, path, size_bytes, mtime, kind, series_slug, content_type, "
        "width, height, fps, duration_s, video_bitrate_bps, is_hdr) "
        "VALUES (1, 'a.mkv', 4000000000, 1, 'EPISODE', 'futurama', 'animation', "
        "1920, 1080, 24, 3600, ?, 0)", (3_000_000_000 * 8 / 3600,))
    for jid, state, out in ((1, "DONE", 4_000_000_000), (2, "DONE", 5_000_000_000),
                            (3, "FAILED", 4_000_000_000)):
        con.execute(
            "INSERT INTO job (id, media_file_id, source_path, codec, profile_name, crf, preset, "
            "state, size_src_bytes, size_out_bytes, finished_at) "
            "VALUES (?, 1, 'a.mkv', 'X265', 'Light', 20, 'slow', ?, 10000000000, ?, 5)",
            (jid, state, out))
    con.execute("UPDATE schema_version SET version = 8")
    con.commit()
    db.close()
    db = Database(path)
    [s] = CompressStatsRepo(db).all()       # job 2: the file is no longer its output
    assert (s.film, s.group, s.crf, s.content_type) == (False, "futurama", 20, "animation")
    assert s.out_bpp / s.src_bpp == pytest.approx(3 / 9)
    db.close()


def test_a_video_bitrate_above_the_file_size_is_capped():
    # Stream statistics claiming 8.4 GB of video in a 4 GB file.
    probe = ProbeResult(
        path="x.mkv", size_bytes=4_000_000_000, duration_s=4840.0, width=1920, height=1080,
        fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
        video_bitrate_bps=13_958_009, overall_bitrate_bps=6_600_000)
    film = Classification(kind=MediaKind.MOVIE, title="X", content_type="animation")
    r = compute_score(probe, film, ScoringConfig(
        rank_codec=Codec.X265, rank_crf=20, compress=fit_compress(_history(), _target)))
    assert r.bpp_real == pytest.approx(4e9 * 8 / (1920 * 1080 * 24 * 4840))
    assert 0 < r.est_gain_bytes < probe.size_bytes


def test_a_season_from_an_efficient_source_gets_its_own_gap():
    # Doctor Who: h264 seasons lose 80 % of their video, the x265 web season 8 %.
    from vlo.scoring.compress import season_key
    s5 = season_key("doctor-who", 5, "hevc")
    s6 = season_key("doctor-who", 6, "h264")
    h264 = [CompressSample("X265", 20, "live_action", False, "doctor-who", 1080, False,
                           0.25, 0.05, "h264", s6)] * 3
    hevc = [CompressSample("X265", 20, "live_action", False, "doctor-who", 1080, False,
                           0.13, 0.12, "hevc", s5)]
    m = fit_compress(_history() + h264 + hevc, _target)
    one = m.video_bpp(codec=Codec.X265, crf=20, content_type="live_action", film=False,
                      group="doctor-who", target=TARGET, src_bpp=0.13, src_codec="hevc", sub=s5)
    assert one > 0.10                      # one finished episode is enough for its season
    other = m.video_bpp(codec=Codec.X265, crf=20, content_type="live_action", film=False,
                        group="doctor-who", target=TARGET, src_bpp=0.25, src_codec="h264", sub=s6)
    assert other < 0.08                    # the h264 seasons keep their own figure


def test_codec_named_in_a_release():
    from vlo.scoring.names import codec_from_name
    assert codec_from_name("/x/Doctor.Who.2005.S05E01.MULTi.1080p.WEB.x265-FW.mkv") == "hevc"
    assert codec_from_name("Show.S01E01.1080p.WEB.H264-GRP.mkv") == "h264"
    assert codec_from_name("Show - S01E01 - Title Bluray-1080p.mkv") == ""
    assert codec_from_name("Film.2020.2160p.AV1.mkv") == "av1"
