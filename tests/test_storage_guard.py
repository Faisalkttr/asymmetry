import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import storage_guard as g
from asymx.ingest import sec

M = g.MIB


def test_thresholds_are_decimal_bytes_and_stricter_than_mib():
    assert g.STOP_BACKFILL_BYTES == 800_000_000 and g.SUSPEND_BULK_BYTES == 850_000_000
    assert abs(g.STOP_BACKFILL_MIB - 762.94) < 0.01 and abs(g.SUSPEND_BULK_MIB - 810.62) < 0.01


def test_levels():
    assert g.level(700_000_000) == "NORMAL"
    assert g.level(760_000_000) == "DAILY_MONITORING"
    assert g.level(799_999_999) == "DAILY_MONITORING"
    assert g.level(800_000_000) == "STOP_NONESSENTIAL_BACKFILL"
    assert g.level(849_999_999) == "STOP_NONESSENTIAL_BACKFILL"
    assert g.level(850_000_000) == "SUSPEND_BULK_INGESTION"
    # the real database on 16 Dec: 765.9 MiB is 803.1 MB, so it is already in the stop band
    assert g.level(int(765.9 * M)) == "STOP_NONESSENTIAL_BACKFILL"


def test_allowed_by_purpose():
    assert g.allowed(820_000_000, "bulk") and not g.allowed(820_000_000, "backfill")
    assert not g.allowed(850_000_000, "bulk") and not g.allowed(850_000_000, "backfill")
    assert g.allowed(799_000_000, "backfill")
    assert g.allowed(int(765.9 * M), "bulk") and not g.allowed(int(765.9 * M), "backfill")


def test_describe_prints_bytes_mb_mib_and_utc_time():
    from datetime import datetime, timezone
    d = g.describe(803_100_000, datetime(2026, 12, 16, 0, 30, 0, tzinfo=timezone.utc))
    assert "803,100,000 bytes" in d and "803.1 MB" in d and "765.9 MiB" in d
    assert d.endswith("at 2026-12-16T00:30:00Z")


def test_check_refuses_loudly_and_reports_ok(monkeypatch, capsys):
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 860_000_000)
    assert g.check("x", "bulk", "promotions") is False
    out = capsys.readouterr().out
    assert "STORAGE GUARD" in out and "promotions" in out and "Nothing deleted" in out
    assert "860,000,000 bytes" in out and "MB" in out and "MiB" in out
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 700_000_000)
    assert g.check("x", "bulk") is True
    assert "STORAGE GUARD ok" in capsys.readouterr().out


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


def test_one_off_exception_runs_past_800_but_stops_at_850():
    from asymx import storage_guard as g
    assert not g.allowed(808_812_544, "backfill")            # normal backfill: blocked
    assert g.allowed(808_812_544, "exception")               # client exception: allowed
    assert g.allowed(849_999_999, "exception")
    assert not g.allowed(850_000_000, "exception")           # hard stop
    assert not g.allowed(850_000_000, "bulk")


def test_quality_tags_only_last_five_years():
    from asymx.ingest import sec
    from datetime import date
    cf = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
        {"end": "2025-12-31", "val": 5, "filed": "2026-02-01", "accn": "A"},
        {"end": "2015-12-31", "val": 4, "filed": "2016-02-01", "accn": "B"}]}}}}}
    rows = sec.raw_fact_rows("1", cf, today=date(2026, 12, 16))["rows"]
    assert [r["period_end"] for r in rows] == ["2025-12-31"]


# ---- D7: StorageUsage = max(Neon, PostgreSQL) ------------------------------------------------
def test_d7_larger_reading_governs():
    u = g.usage(822_200_000, 846_300_000)
    assert u["bytes"] == 846_300_000 and u["source"] == "NEON"
    assert g.headroom(u) == 3_700_000                      # the client's measured 3.7 MB
    u2 = g.usage(860_000_000, 846_300_000)
    assert u2["bytes"] == 860_000_000 and u2["source"] == "POSTGRESQL"


def test_d7_no_neon_reading_is_labelled_not_assumed_safe():
    u = g.usage(822_200_000)
    assert u["source"] == "POSTGRESQL_ONLY" and not u["neon_supplied"]


def test_d7_check_blocks_on_neon_figure_when_postgres_is_under(monkeypatch, capsys):
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 822_200_000)
    env = {"NEON_LOGICAL_SIZE_BYTES": "851,000,000"}
    assert g.check("x", "bulk", "promotions", env=env) is False
    out = capsys.readouterr().out
    assert "governing: NEON" in out and "Nothing deleted" in out
    assert g.check("x", "bulk", "promotions", env={}) is True       # same DB, no reading
    assert "POSTGRESQL_ONLY" in capsys.readouterr().out


def test_d7_exception_purpose_still_stops_at_850_on_neon_figure(monkeypatch):
    monkeypatch.setattr(g, "db_bytes", lambda dsn: 801_000_000)
    assert g.check("x", "exception", env={"NEON_LOGICAL_SIZE_BYTES": "849000000"}) is True
    assert g.check("x", "exception", env={"NEON_LOGICAL_SIZE_BYTES": "850000000"}) is False


def test_d7_malformed_reading_fails_loudly_not_silently_ignored():
    import pytest
    for bad in ("abc", "0", "-5"):
        with pytest.raises(ValueError):
            g.neon_reading({"NEON_LOGICAL_SIZE_BYTES": bad})
    assert g.neon_reading({}) is None and g.neon_reading({"NEON_LOGICAL_SIZE_BYTES": " "}) is None


def test_d7_workflows_that_grow_the_db_receive_the_neon_reading():
    import glob
    for f in ("daily", "backfill_survival_tags", "backfill_quality_tags", "storage_monitor"):
        s = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", f + ".yml")).read()
        assert "NEON_LOGICAL_SIZE_BYTES: ${{ vars.NEON_LOGICAL_SIZE_BYTES }}" in s, f
