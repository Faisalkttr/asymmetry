"""Chunked, resumable, checksummed snapshot (D9/D11) and the facts-source switch. No database."""
import datetime as dt
import gzip
import json
import os
import sys
from decimal import Decimal

import pytest

from asymx import egress_guard
from asymx import facts_source as FS
from asymx import snapshot as SN

COMPANIES = [
    dict(cik=1, ticker="AAA", name="A Co", sic="3570", exchange="NYSE",
         reporting_continuity="CONTINUOUS", security_class="COMMON"),
    dict(cik=2, ticker="BBB", name="B Co", sic="2834", exchange="NASDAQ",
         reporting_continuity="CONTINUOUS", security_class="COMMON"),
]


def _fact(i, cik, tag, value, filed, end="2024-12-31", dim=None, quarantined=False):
    return dict(raw_fact_id=i, cik=cik, taxonomy="us-gaap", tag=tag, unit="USD",
                value=Decimal(value), decimals=-3, period_start=dt.date(2024, 1, 1),
                period_end=dt.date.fromisoformat(end), fy=2024, fp="FY", form="10-K",
                accession=f"0001-{i}", filed_at=dt.date.fromisoformat(filed),
                dimension_key=dim, quarantined=quarantined)


def make_facts(n_core=7):
    facts = [_fact(i, 1 if i % 2 else 2, "Revenues" if i % 3 else "NetIncomeLoss", str(100 + i),
                   "2025-02-01") for i in range(1, n_core + 1)]
    facts += [_fact(100, 1, "Revenues", "40", "2025-02-01", dim="Segment=Product"),
              _fact(101, 1, "Revenues", "60", "2025-02-01", dim="Segment=Service"),
              _fact(200, 2, "Revenues", "9999999", "2025-02-01", quarantined=True)]
    return facts


FACTS = make_facts()


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConn:
    """Interprets the export's keyset queries against FACTS and records every fetch."""

    def __init__(self, facts=None, meter=None):
        self.facts = FACTS if facts is None else facts
        self.meter = meter
        self.calls = []
        self.statements = []

    def execute(self, sql, args=None):
        self.statements.append(sql)
        if "FROM companies" in sql:
            return _Res(COMPANIES)
        if "FROM facts_raw" in sql:
            ciks, cutoff, lo, hi, limit = args
            cutoff = dt.date.fromisoformat(str(cutoff))
            phase = next(p for p, frag in SN.PHASE_SQL.items() if frag in sql)
            self.calls.append((phase, lo, hi, limit))
            def in_phase(f):
                dim, q = bool(f["dimension_key"]), f["quarantined"]
                return {"core": not dim and not q, "dimensioned": dim and not q, "quarantined": q}[phase]
            rows = sorted((f for f in self.facts if f["cik"] in ciks and f["filed_at"] <= cutoff
                           and in_phase(f) and lo < f["raw_fact_id"] <= hi), key=lambda f: f["raw_fact_id"])[:limit]
            if self.meter:
                for r in rows:
                    self.meter.add([r[c] for c in SN.FACT_COLUMNS])
            return _Res(rows)
        return _Res([])


CUT = dt.date(2026, 1, 1)


def _export(tmp_path, **kw):
    out = str(tmp_path / "snap")
    kw.setdefault("chunk_rows", 3)
    kw.setdefault("snapshot_id", "snap-test")
    meta = SN.export(FakeConn(), out, cutoff=CUT, **kw)
    return out, meta


# ---------------------------------------------------------------- export and reader
def test_export_is_read_only_keyset_and_scoped(tmp_path):
    c = FakeConn()
    SN.export(c, str(tmp_path / "s"), cutoff=CUT, chunk_rows=3, snapshot_id="x")
    assert c.statements[0] == "SET TRANSACTION READ ONLY"
    sql = SN.CHUNK_SQL
    assert "raw_fact_id > %s" in sql and "ORDER BY raw_fact_id" in sql and "OFFSET" not in sql.upper()
    assert "LIMIT" in sql and "cik = ANY" in sql
    # keyset: every fetch after the first in a phase starts after the previous chunk's last id
    core = [c_ for c_ in c.calls if c_[0] == "core"]
    assert [x[1] for x in core] == [0, 3, 6, 7] or core[0][1] == 0 and all(a[1] < b[1] for a, b in zip(core, core[1:]))


def test_full_scope_counts_and_manifest(tmp_path):
    out, m = _export(tmp_path)
    assert m["rows_by_phase"] == {"core": 7, "dimensioned": 2, "quarantined": 1}
    assert m["total_rows"] == 10 and m["complete_scope"] == "full" and m["distinct_tags"] == 2
    assert m["dimensioned_rows_in_export"] == 2 and m["format"] == SN.FORMAT
    assert all(len(c["sha256"]) == 64 and c["first_id"] <= c["last_id"] and c["bytes"] > 0
               and c["rows"] <= 3 for c in m["chunks"])
    assert m["cutoff"] == str(CUT) and m["snapshot_id"] == "snap-test" and m["manifest_sha256"]


def test_normal_selection_never_sees_quarantined_or_dimensioned(tmp_path):
    out, _ = _export(tmp_path)
    s = SN.Snapshot(out)
    assert all(not r["dimension_key"] and not r["quarantined"] for cik in (1, 2) for r in s.rows(cik))
    assert 9999999 not in [int(r["value"]) for r in s.rows(2)]
    # forensic access is explicit, and dimensioned components stay separate rows (never summed)
    dims = s.forensic_rows(1, "dimensioned")
    assert sorted(str(r["value"]) for r in dims) == ["40", "60"]
    assert [int(r["value"]) for r in s.forensic_rows(2, "quarantined")] == [9999999]
    with pytest.raises(SN.SnapshotError):
        s.forensic_rows(1, "core")


def test_round_trip_types_decimals_and_filters(tmp_path):
    out, _ = _export(tmp_path)
    s = SN.Snapshot(out)
    r = s.rows(1)[0]
    assert isinstance(r["value"], Decimal) and isinstance(r["filed_at"], dt.date) and r["decimals"] == -3
    assert s.rows(1, asof="2024-06-01") == []
    assert {x["tag"] for x in s.rows(1, tags=["NetIncomeLoss"])} <= {"NetIncomeLoss"}
    assert s.rows(99) == []


def test_export_has_no_tag_filter():
    assert "tag" not in SN.PHASE_SQL["core"] and "tag =" not in SN.CHUNK_SQL


def test_two_exports_are_byte_identical(tmp_path):
    a, ma = _export(tmp_path / "a")
    b, mb = _export(tmp_path / "b")
    assert ma["manifest_sha256"] == mb["manifest_sha256"]
    for rec in ma["chunks"]:
        assert open(os.path.join(a, rec["file"]), "rb").read() == open(os.path.join(b, rec["file"]), "rb").read()


# ---------------------------------------------------------------- D11 resume
def test_budget_stop_keeps_verified_chunks_and_resume_never_refetches_them(tmp_path):
    out = str(tmp_path / "snap")
    m1 = egress_guard.Meter(budget=500)                          # one chunk fits, the second does not
    c1 = FakeConn(meter=m1)
    with pytest.raises(egress_guard.EgressBudgetExceeded):
        SN.export(c1, out, cutoff=CUT, chunk_rows=3, snapshot_id="snap-test", meter=m1)
    prog = json.load(open(os.path.join(out, "progress.json")))
    assert 1 <= len(prog["chunks"]) < 5 and not os.path.exists(os.path.join(out, "meta.json"))
    done_last = {c["phase"]: c["last_id"] for c in prog["chunks"]}

    c2 = FakeConn()
    meta = SN.export(c2, out, cutoff=CUT, chunk_rows=3, snapshot_id="snap-test")
    # the resumed run only asked for ids AFTER the last confirmed id of each interrupted phase
    for phase, lo, hi, limit in c2.calls:
        if phase in done_last:
            assert lo >= done_last[phase]
    assert meta["total_rows"] == 10
    # and the result is identical to an uninterrupted export
    clean, mc = _export(tmp_path / "clean")
    assert meta["manifest_sha256"] == mc["manifest_sha256"]


def test_corrupt_chunk_is_refetched_by_its_exact_id_range_only(tmp_path):
    out, m = _export(tmp_path)
    os.remove(os.path.join(out, "meta.json"))
    victim = m["chunks"][1]
    with open(os.path.join(out, victim["file"]), "ab") as f:
        f.write(b"garbage")
    c = FakeConn()
    meta = SN.export(c, out, cutoff=CUT, chunk_rows=3, snapshot_id="snap-test")
    refetch = [x for x in c.calls if x[2] == victim["last_id"]]
    assert len(refetch) == 1 and refetch[0][0] == victim["phase"]
    assert len(c.calls) <= 3                      # nothing else was downloaded again
    assert meta["manifest_sha256"] == m["manifest_sha256"]


def test_resume_refuses_a_changed_cutoff_or_scope(tmp_path):
    out, _ = _export(tmp_path)
    with pytest.raises(SN.SnapshotError, match="frozen plan"):
        SN.export(FakeConn(), out, cutoff=dt.date(2026, 2, 1), chunk_rows=3, snapshot_id="snap-test")
    with pytest.raises(SN.SnapshotError, match="frozen plan"):
        SN.export(FakeConn(), out, cutoff=CUT, chunk_rows=5, snapshot_id="snap-test")


def test_new_filings_after_the_frozen_cutoff_do_not_enter_the_snapshot(tmp_path):
    late = _fact(300, 1, "Revenues", "5", "2026-03-01")
    facts = make_facts() + [late]
    out = str(tmp_path / "snap")
    meta = SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=3, snapshot_id="x")
    assert meta["total_rows"] == 10


def test_scoped_count_reconciliation_accepts_a_match_and_refuses_a_mismatch(tmp_path):
    ok = dict(undimensioned_rows=7, dimensioned_rows=2, quarantined_rows=1)
    meta = SN.export(FakeConn(), str(tmp_path / "ok"), cutoff=CUT, chunk_rows=3, snapshot_id="x", scoped_count=ok)
    assert meta["reconciliation"]["matches"] is True
    bad = dict(ok, undimensioned_rows=8)
    with pytest.raises(SN.SnapshotError, match="scoped count"):
        SN.export(FakeConn(), str(tmp_path / "bad"), cutoff=CUT, chunk_rows=3, snapshot_id="x", scoped_count=bad)


def test_core_only_export_is_labelled_partial_and_priority_ordered(tmp_path):
    out, m = _export(tmp_path, phases=("core",))
    assert m["complete_scope"] == "partial: core" and m["rows_by_phase"] == {"core": 7}
    assert SN.Snapshot(out).row_count() == 7


def test_chunk_records_carry_the_required_fields(tmp_path):
    _, m = _export(tmp_path)
    need = {"phase", "n", "first_id", "last_id", "rows", "bytes", "sha256", "file"}
    assert all(need <= set(c) for c in m["chunks"])
    assert {"snapshot_id", "cutoff", "format", "chunk_rows"} <= set(m)


def test_incomplete_export_cannot_be_read(tmp_path):
    out = str(tmp_path / "snap")
    m1 = egress_guard.Meter(budget=500)
    with pytest.raises(egress_guard.EgressBudgetExceeded):
        SN.export(FakeConn(meter=m1), out, cutoff=CUT, chunk_rows=3, snapshot_id="x", meter=m1)
    with pytest.raises(SN.SnapshotError, match="incomplete"):
        SN.Snapshot(out)


# ---------------------------------------------------------------- reader integrity
def test_chunk_checksum_mismatch_is_refused(tmp_path):
    out, m = _export(tmp_path)
    with open(os.path.join(out, m["chunks"][0]["file"]), "ab") as f:
        f.write(b"x")
    with pytest.raises(SN.SnapshotError, match="checksum"):
        SN.Snapshot(out)


def test_row_count_mismatch_is_refused(tmp_path):
    out, m = _export(tmp_path)
    m["total_rows"] = 11
    json.dump(m, open(os.path.join(out, "meta.json"), "w"))
    with pytest.raises(SN.SnapshotError, match="total row count"):
        SN.Snapshot(out)


def test_manifest_tampering_is_refused(tmp_path):
    out, m = _export(tmp_path)
    m["chunks"][0]["rows"] += 1
    json.dump(m, open(os.path.join(out, "meta.json"), "w"))
    with pytest.raises(SN.SnapshotError, match="manifest checksum"):
        SN.Snapshot(out)


@pytest.mark.parametrize("old", ["asymx-facts-snapshot/1", "asymx-facts-snapshot/2"])
def test_old_formats_are_rejected_explicitly(tmp_path, old):
    out, m = _export(tmp_path)
    m["format"] = old
    json.dump(m, open(os.path.join(out, "meta.json"), "w"))
    with pytest.raises(SN.SnapshotError, match="no longer accepted"):
        SN.Snapshot(out)


def test_snapshot_flag_says_resumable():
    assert SN.RESUMABLE is True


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
    out = str(tmp_path / "snap")
    SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=3, snapshot_id="q")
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
    assert "snapshot_run_id: 12345" in txt and "manifest sha256:" in txt
    assert "VERIFICATION QUEUE" in txt and "warnings (non-blocking" in txt
    q = (tmp_path / "quality_tier1_verification_queue.csv").read_text()
    assert "AAA" in q and "blocking" in q and "BBB" in q and "warning" in q


def test_export_job_stops_at_budget_keeps_chunks_and_resumes(tmp_path, monkeypatch, capsys):
    import contextlib, importlib
    from asymx import store
    out = str(tmp_path / "snap")
    monkeypatch.setenv("SNAPSHOT_DIR", out)
    monkeypatch.setenv("SNAPSHOT_CUTOFF", "2026-01-01")
    monkeypatch.setenv("CHUNK_ROWS", "3")
    monkeypatch.setenv("SCOPED_COUNT_JSON", json.dumps(
        dict(undimensioned_rows=7, dimensioned_rows=2, quarantined_rows=1)))
    monkeypatch.setenv("EXPORT_AUTHORIZATION_REF", "client letter test")
    monkeypatch.setenv("EGRESS_BUDGET_MB", "0.012")          # = the 10-row formula ceiling
    mod = importlib.import_module("jobs.export_snapshot")

    def run(budget):
        m = egress_guard.Meter(budget=budget)
        monkeypatch.setattr(egress_guard, "METER", m)
        monkeypatch.setattr(mod.egress_guard, "METER", m)

        @contextlib.contextmanager
        def conn(_dsn):
            yield FakeConn(meter=m)
        monkeypatch.setattr(store, "conn", conn)
        mod.main()

    with pytest.raises(SystemExit) as e:
        run(500)
    assert e.value.code == 4
    txt = capsys.readouterr().out
    assert "STOPPED AT THE AUTHORISED BUDGET" in txt and "verified chunks" in txt
    assert not os.path.exists(os.path.join(out, "meta.json"))
    run(None)                                                    # a further authorisation: resume
    txt = capsys.readouterr().out
    assert "complete (full)" in txt and "reconciliation with the scoped count" in txt
    assert SN.Snapshot(out).meta["total_rows"] == 10


def test_job_requires_a_frozen_cutoff(monkeypatch):
    import importlib
    monkeypatch.delenv("SNAPSHOT_CUTOFF", raising=False)
    mod = importlib.import_module("jobs.export_snapshot")
    with pytest.raises(SystemExit, match="SNAPSHOT_CUTOFF is required"):
        mod.main()


def test_quarantine_reason_is_derived_labelled_and_never_invented(tmp_path):
    facts = [_fact(1, 1, "Revenues", "5", "2025-02-01", quarantined=True),
             _fact(2, 1, "Assets", "5", "2025-02-01", quarantined=True)]
    facts[0]["period_start"] = None                      # matches the defect rule
    facts[1]["period_start"] = "2024-01-01"              # flagged outside the repo's rule
    out = str(tmp_path / "s")
    SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=5, snapshot_id="qr")
    rows = {r["tag"]: r for r in SN.Snapshot(out).forensic_rows(1, "quarantined")}
    assert rows["Revenues"]["quarantine_reason"] == "DEFECT_TAG_NULL_PERIOD_START"
    assert rows["Revenues"]["quarantine_reason_basis"] == "DERIVED_FROM_RULE"
    assert rows["Assets"]["quarantine_reason"] == "REASON_NOT_RECORDED"
    assert rows["Assets"]["quarantine_reason_basis"] == "NOT_RECORDED"


def test_future_quarantines_record_reason_rule_version_and_time_without_touching_the_export():
    """Client 20 Dec. The export's column list is unchanged on purpose: the new columns do not
    exist in production until the quarantine job runs, and an export selecting them would fail."""
    from asymx import quarantine_rules as QR
    job = open(os.path.join(os.path.dirname(__file__), "..", "jobs", "quarantine_duration_defects.py")).read()
    assert "quarantine_reason = %s" in job and "quarantine_rule_version = %s" in job and "quarantined_at = now()" in job
    assert QR.RULE_VERSION and QR.RULE_DEFECT_NULL_START
    schema = open(os.path.join(os.path.dirname(__file__), "..", "sql", "schema.sql")).read()
    for col in QR.RECORDED_COLUMNS:
        assert f"ADD COLUMN IF NOT EXISTS {col}" in schema
    assert not any(c in SN.FACT_COLUMNS for c in QR.RECORDED_COLUMNS)


def test_dashboard_exports_tab_never_fetches_a_table_just_to_draw_a_button():
    """Rendering the Exports tab used to pull every table in full (facts_raw included) from Neon."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "streamlit_app.py")).read()
    tab = src[src.index('elif nav == "Exports":'):]
    calls = [i for i in range(len(tab)) if tab.startswith("export_table(", i)]
    assert calls, "export_table must still be used on demand"
    for i in calls:
        window = tab[max(0, i - 400):i]
        assert 'st.session_state.get(f"prepared_' in window, "export_table called outside a Prepare gate"
    assert '"facts": "Too large' in tab                      # the 1M-row table is not offered at all
    assert "Prepare CSV" in tab


def test_dashboard_fails_fast_and_caches_slow_moving_figures():
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "streamlit_app.py")).read()
    assert "for attempt in range(2):" in src and "connect_timeout=8" in src
    assert "def _run(sql, params=None, attempts=2, timeout=10)" in src
    assert "ttl=600" in src[src.index("def boot()") - 120:src.index("def boot()")]
    for fn in ("def universe_rows()", "def query("):
        assert "ttl=900" in src[src.index(fn) - 120:src.index(fn)], fn


def test_filings_by_type_is_loaded_only_on_button_click():
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "streamlit_app.py")).read()
    core = src[src.index('CORE_SQL = """'):src.index('QUALS_SQL = """')]
    assert "forms" not in core and "GROUP BY form" not in core      # not part of the page-load query
    tab = src[src.index('if nav == "Command":'):src.index('elif nav == "Universe":')]
    i = tab.index("forms_by_type()")
    assert 'st.session_state.get("show_forms")' in tab[:i] and "Show filings by type" in tab
    assert tab.count("forms_by_type()") == 1


def test_dashboard_uses_its_own_icon_file():
    root = os.path.join(os.path.dirname(__file__), "..")
    src = open(os.path.join(root, "app", "streamlit_app.py")).read()
    assert 'page_icon=_ICON' in src and "assets" in src
    png = os.path.join(root, "app", "assets", "icon.png")
    assert os.path.getsize(png) > 500 and open(png, "rb").read(8) == b"\x89PNG\r\n\x1a\n"


def test_dashboard_stops_retrying_a_database_that_is_down():
    """Screenshot 21 Dec: every empty section waited ~20 s for its own failed connection."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "streamlit_app.py")).read()
    assert "_DB_DOWN = not LIVE" in src
    run = src[src.index("def _run("):src.index("@st.cache_data", src.index("def _run("))]
    assert "if _DB_DOWN or not dsn():" in run and run.index("_DB_DOWN") < run.index("psycopg.connect")
    assert "bud = llm_budget_rows()" in src
    assert 'query("SELECT day, provider, calls, tokens FROM llm_budget' in src[src.index("def llm_budget_rows"):]
    body = src[src.index('if nav == "Command":'):src.index('elif nav == "Universe":')]
    assert "query(" not in body        # no uncached, uncaught query left on the home tab
