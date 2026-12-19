"""Snapshot export/readback and the facts-source switch. No database needed."""
import datetime as dt
import os
from decimal import Decimal

import pytest

from asymx import snapshot as SN
from asymx import facts_source as FS

COMPANIES = [
    dict(cik=1, ticker="AAA", name="A Co", sic="3570", exchange="NYSE",
         reporting_continuity="CONTINUOUS", security_class="COMMON"),
    dict(cik=2, ticker="BBB", name="B Co", sic="2834", exchange="NASDAQ",
         reporting_continuity="CONTINUOUS", security_class="COMMON"),
]


def _fact(i, cik, tag, value, filed, end="2024-12-31"):
    return dict(raw_fact_id=i, cik=cik, taxonomy="us-gaap", tag=tag, unit="USD",
                value=Decimal(value), decimals=-3, period_start=dt.date(2024, 1, 1),
                period_end=dt.date.fromisoformat(end), fy=2024, fp="FY", form="10-K",
                accession=f"0001-{i}", filed_at=dt.date.fromisoformat(filed),
                dimension_key=None)


FACTS = [
    _fact(1, 1, "Revenues", "1000.50", "2025-02-01"),
    _fact(2, 1, "NetIncomeLoss", "-20", "2025-02-01"),
    _fact(3, 1, "Revenues", "1100", "2025-08-01"),
    _fact(4, 2, "Revenues", "5", "2025-03-01"),
]


class _Cur:
    def __init__(self, rows):
        self.rows, self.itersize = rows, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        pass

    def __iter__(self):
        return iter(self.rows)


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self):
        self.statements = []

    def execute(self, sql, args=None):
        self.statements.append(sql)
        return _Res(COMPANIES)

    def cursor(self, name=None):
        return _Cur(FACTS)


def _export(tmp_path):
    out = str(tmp_path / "snap")
    meta = SN.export(FakeConn(), out, asof=dt.date(2026, 1, 1))
    return out, meta


def test_export_is_read_only_and_scoped(tmp_path):
    c = FakeConn()
    SN.export(c, str(tmp_path / "s"), asof=dt.date(2026, 1, 1))
    assert c.statements[0] == "SET TRANSACTION READ ONLY"
    assert "WHERE active" in c.statements[1]
    assert "dimension_key" in SN.FACTS_SQL and "quarantined" in SN.FACTS_SQL


def test_round_trip_types_and_counts(tmp_path):
    out, meta = _export(tmp_path)
    assert meta["facts"]["rows"] == 4 and meta["companies"]["rows"] == 2
    s = SN.Snapshot(out)
    rows = s.rows(1)
    assert len(rows) == 3
    r = rows[0]
    assert r["value"] == Decimal("1000.50") and isinstance(r["value"], Decimal)
    assert r["filed_at"] == dt.date(2025, 2, 1) and isinstance(r["period_end"], dt.date)


def test_asof_and_tag_filters(tmp_path):
    out, _ = _export(tmp_path)
    s = SN.Snapshot(out)
    assert len(s.rows(1, asof="2025-06-01")) == 2           # later restatement excluded
    assert [r["tag"] for r in s.rows(1, tags=["NetIncomeLoss"])] == ["NetIncomeLoss"]
    assert s.rows(99) == []


def test_export_is_deterministic(tmp_path):
    a, ma = _export(tmp_path / "a")
    b, mb = _export(tmp_path / "b")
    assert ma["facts"]["sha256"] == mb["facts"]["sha256"]


def test_checksum_mismatch_is_refused(tmp_path):
    out, _ = _export(tmp_path)
    with open(os.path.join(out, "facts.jsonl.gz"), "ab") as f:
        f.write(b"x")
    with pytest.raises(SN.SnapshotError):
        SN.Snapshot(out)


def test_count_mismatch_is_refused(tmp_path):
    import json
    out, _ = _export(tmp_path)
    p = os.path.join(out, "meta.json")
    m = json.load(open(p))
    m["facts"]["rows"] = 5
    json.dump(m, open(p, "w"))
    with pytest.raises(SN.SnapshotError):
        SN.Snapshot(out)


def test_open_source_prefers_snapshot_and_never_touches_db(tmp_path, monkeypatch):
    out, _ = _export(tmp_path)
    src = FS.open_source({"FACTS_SNAPSHOT": out})
    assert src.kind == "snapshot"
    assert [c["ticker"] for c in src.companies()] == ["AAA", "BBB"]
    assert set(src.all_rows(asof="2026-01-01")) == {1, 2}
    assert "no database access" in src.describe()


def test_open_source_falls_back_to_database():
    src = FS.open_source({}, dsn="postgres://x")
    assert src.kind == "database"


@pytest.mark.parametrize("mod", ["evaluate_survival_coverage", "measure_quality_tier1",
                                 "handcheck_quality", "handcheck_survival"])
def test_read_only_jobs_run_from_snapshot_without_database(tmp_path, monkeypatch, mod):
    import importlib
    out, _ = _export(tmp_path)
    monkeypatch.setenv("FACTS_SNAPSHOT", out)
    monkeypatch.delenv("NEON_DSN", raising=False)
    monkeypatch.chdir(tmp_path)
    from asymx import egress_guard
    monkeypatch.setattr(egress_guard, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("DB opened")))
    m = importlib.import_module(f"jobs.{mod}")
    try:
        m.main()
    except SystemExit as e:      # hand-checks exit 1 when a locked ticker is absent
        assert e.code in (0, 1)


def test_two_exports_are_byte_identical(tmp_path):
    a, _ = _export(tmp_path / "a")
    b, _ = _export(tmp_path / "b")
    for name in ("facts.jsonl.gz", "companies.jsonl.gz"):
        assert open(os.path.join(a, name), "rb").read() == open(os.path.join(b, name), "rb").read()


def test_decimals_round_trips(tmp_path):
    out, meta = _export(tmp_path)
    assert "decimals" in meta["fact_columns"]
    assert {r["decimals"] for r in SN.Snapshot(out).rows(1)} == {-3}


def test_format_1_is_rejected_explicitly(tmp_path):
    import json
    out, _ = _export(tmp_path)
    p = os.path.join(out, "meta.json")
    m = json.load(open(p))
    m["format"] = "asymx-facts-snapshot/1"
    json.dump(m, open(p, "w"))
    with pytest.raises(SN.SnapshotError, match="no longer accepted"):
        SN.Snapshot(out)


def test_export_has_no_tag_filter():
    """The snapshot carries ALL tags present in facts_raw (Tier 2/3 need them)."""
    assert "tag =" not in SN.FACTS_SQL and "ANY(%s)" in SN.FACTS_SQL.split("cik")[1][:20]
    assert "tags" not in SN.export.__code__.co_varnames


def test_open_source_fails_closed_when_paused_without_snapshot():
    from asymx import egress_guard
    with pytest.raises(FS.FactsSourceConfigError, match="NEON_PAUSED"):
        FS.open_source({"NEON_PAUSED": "true"}, dsn="postgres://x")


def test_open_source_snapshot_works_while_paused(tmp_path):
    out, _ = _export(tmp_path)
    src = FS.open_source({"NEON_PAUSED": "true", "FACTS_SNAPSHOT": out})
    assert src.kind == "snapshot"


def test_dashboard_cannot_connect_while_paused():
    s = open(os.path.join(os.path.dirname(__file__), "..", "app", "streamlit_app.py")).read()
    assert "def paused()" in s and "st.stop()" in s
    assert s.index("if paused():\n    st.error") < s.index("H, F, QUALS, LIVE = boot()")
    assert "NOT CURRENT DATA" in s


def test_quality_job_writes_verification_queue_and_header(tmp_path, monkeypatch, capsys):
    import importlib, sys
    facts = [
        _fact(1, 1, "Revenues", "20000000", "2025-02-01"),
        _fact(2, 1, "Revenues", "0", "2025-08-01"),            # zero-to-material: blocking
        _fact(3, 2, "Revenues", "500", "2025-02-01"),
        _fact(4, 2, "Revenues", "3000", "2025-08-01"),         # sub-material: warning
    ]
    monkeypatch.setattr(sys.modules[__name__], "FACTS", facts)
    out, _ = _export(tmp_path)
    monkeypatch.setenv("FACTS_SNAPSHOT", out)
    monkeypatch.setenv("SNAPSHOT_RUN_ID", "12345")
    monkeypatch.delenv("NEON_DSN", raising=False)
    monkeypatch.chdir(tmp_path)
    m = importlib.import_module("jobs.measure_quality_tier1")
    try:
        m.main()
    except SystemExit:
        pass
    txt = capsys.readouterr().out
    assert "snapshot_run_id: 12345" in txt and "facts sha256:" in txt
    assert "VERIFICATION QUEUE" in txt and "warnings (non-blocking" in txt
    q = (tmp_path / "quality_tier1_verification_queue.csv").read_text()
    assert "AAA" in q and "blocking" in q and "BBB" in q and "warning" in q
