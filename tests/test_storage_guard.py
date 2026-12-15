import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import storage_guard as g
from asymx.ingest import sec

M = g.MIB


def test_levels_use_mib_thresholds():
    assert g.level(700 * M) == "NORMAL"
    assert g.level(760 * M) == "DAILY_MONITORING"
    assert g.level(800 * M) == "STOP_NONESSENTIAL_BACKFILL"
    assert g.level(850 * M) == "SUSPEND_BULK_INGESTION"
    # the backfill job's old decimal "803 MB" was 766 MiB: still below the stop line
    assert g.level(803_000_000) == "DAILY_MONITORING"


def test_allowed_by_purpose():
    assert g.allowed(820 * M, "bulk") and not g.allowed(820 * M, "backfill")
    assert not g.allowed(850 * M, "bulk") and not g.allowed(850 * M, "backfill")
    assert g.allowed(799 * M, "backfill")


def test_check_refuses_loudly(monkeypatch, capsys):
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 860 * M)
    assert g.check("x", "bulk", "promotions") is False
    out = capsys.readouterr().out
    assert "STORAGE GUARD" in out and "promotions" in out and "Nothing deleted" in out
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 700 * M)
    assert g.check("x", "bulk") is True


def _cf(tag, ends, unit="USD"):
    return {"facts": {"us-gaap": {tag: {"units": {unit: [
        {"end": e, "filed": "2026-02-20", "val": 1, "accn": "A", "start": None} for e in ends]}}}}}


TODAY = date(2026, 12, 15)


def test_survival_tags_limited_to_recent_window():
    cf = _cf("LongTermDebt", ["2015-12-31", "2021-12-31", "2025-12-31"])
    out = sec.raw_fact_rows("1", cf, today=TODAY)
    assert sorted(r["period_end"] for r in out["rows"]) == ["2021-12-31", "2025-12-31"]
    assert out["skipped"] == 1


def test_other_tags_keep_full_history():
    assert "Revenues" in sec.TAGSET and "Revenues" not in sec.SURVIVAL_TAGS
    cf = _cf("Revenues", ["2010-12-31", "2025-12-31"])
    assert len(sec.raw_fact_rows("1", cf, today=TODAY)["rows"]) == 2


def test_survival_set_matches_backfill_and_tags():
    assert len(sec.SURVIVAL_TAGS) == 18 and sec.SURVIVAL_TAGS <= sec.TAGSET
    from jobs import backfill_survival_tags as b
    assert b.NEW == set(sec.SURVIVAL_TAGS)


def test_daily_job_has_guards():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "jobs", "daily.py")).read()
    assert src.count("storage_guard.check") >= 2
