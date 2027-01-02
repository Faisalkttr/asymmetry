"""Egress guard: pause switch and byte meter. No database connection is made."""
import os, sys, glob
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import egress_guard as G, store


def _make_rows(budget, rows):
    G.reset(budget)
    factory = G._metered(lambda cursor: (lambda values: tuple(values)))
    make = factory(None)
    return [make(r) for r in rows]


@pytest.mark.parametrize("v,exp", [("true", True), ("TRUE", True), ("1", True), ("yes", True),
                                   ("", False), ("false", False), ("0", False), (None, False)])
def test_is_paused_values(v, exp):
    env = {} if v is None else {"NEON_PAUSED": v}
    assert G.is_paused(env) is exp


def test_connect_refuses_while_paused(monkeypatch):
    monkeypatch.setenv("NEON_PAUSED", "true")
    with pytest.raises(G.NeonPaused):
        G.connect("postgresql://nobody@invalid/db")
    with pytest.raises(G.NeonPaused):
        store.conn("postgresql://nobody@invalid/db")          # the shared choke point


def test_budget_parsing():
    assert G.budget_bytes({"EGRESS_BUDGET_MB": "50"}) == 50_000_000
    assert G.budget_bytes({"EGRESS_BUDGET_MB": "0.5"}) == 500_000
    assert G.budget_bytes({}) is None
    assert G.budget_bytes({"EGRESS_BUDGET_MB": "abc"}) is None
    assert G.budget_bytes({"EGRESS_BUDGET_MB": "0"}) is None


def test_meter_counts_and_passes_under_budget():
    rows = _make_rows(1_000, [("abcde", 123, None), (b"xy", 1.5, "z")])
    assert len(rows) == 2
    assert G.METER.rows == 2
    assert G.METER.bytes == (5 + 3 + 1) + (2 + 3 + 1)


def test_meter_stops_job_over_budget():
    with pytest.raises(G.EgressBudgetExceeded):
        _make_rows(20, [("x" * 10,), ("y" * 10,), ("z" * 10,)])
    assert G.METER.bytes > 20


def test_no_budget_means_meter_only():
    _make_rows(None, [("x" * 1000,)] * 50)
    assert G.METER.bytes == 50_000 and "budget none" in G.METER.summary()


def test_every_database_workflow_is_gated():
    """The pause variable must guard every workflow that holds the DSN."""
    for f in glob.glob(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "*.yml")):
        s = open(f).read()
        if "NEON_DSN" in s:
            assert "vars.NEON_PAUSED != 'true'" in s, f
            assert "NEON_PAUSED: ${{ vars.NEON_PAUSED }}" in s, f


def test_no_direct_psycopg_connect_outside_guard():
    root = os.path.join(os.path.dirname(__file__), "..")
    for pat in ("asymx/**/*.py", "jobs/*.py"):
        for f in glob.glob(os.path.join(root, pat), recursive=True):
            if f.endswith("egress_guard.py"):
                continue
            assert "psycopg.connect(" not in open(f).read(), f


READ_ONLY = {"measure_survival_coverage", "measure_quality_tier1", "measure_quality_coverage",
             "handcheck_survival", "handcheck_quality", "evaluate_survival_coverage",
             "golden_check", "golden_evidence", "storage_report", "archive_readiness",
             "provenance", "diagnose", "coverage_bias", "verify_pit", "verify_step0",
             "smoke", "storage_monitor", "export_snapshot", "scoped_count",
             "delta_scoped_count"}


def test_read_only_workflows_have_a_budget():
    """New read-only DB workflows must carry an egress budget (lint)."""
    base = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
    for name in READ_ONLY:
        s = open(os.path.join(base, name + ".yml")).read()
        assert "BUDGET_MB" in s, name


def test_unknown_db_workflow_must_be_classified():
    """A workflow holding NEON_DSN that is neither read-only nor a known writer fails here,
    so adding a job forces a decision about its budget."""
    writers = {"daily", "weekly", "bootstrap", "backfill_quality_tags", "backfill_survival_tags",
               "backfill_sic", "archive_facts", "classify_duration", "quarantine_duration_defects", "quarantine_duration",
               "rebuild_quarterly", "repair_facts", "requalify", "coverage_screen", "golden_set",
               "verify_idempotency", "storage_audit"}
    base = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
    for f in glob.glob(os.path.join(base, "*.yml")):
        name = os.path.basename(f)[:-4]
        if "NEON_DSN" in open(f).read():
            assert name in READ_ONLY or name in writers, f"classify workflow {name}"


def test_fred_frozen_unless_allowed(monkeypatch):
    from asymx.ingest import fred
    monkeypatch.delenv("ALLOW_MACRO_INGEST", raising=False)
    import pytest
    with pytest.raises(fred.MacroIngestDisabled):
        fred.fetch_vintage("DGS10", "2026-12-19")
    with pytest.raises(fred.MacroIngestDisabled):
        fred.observations("DGS10", "2026-12-19")


def test_tee_steps_use_pipefail_shell():
    """`cmd | tee file` hides a failing cmd (run 50098210757 was green with no output).
    Every such step must set shell: bash, which enables pipefail."""
    base = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
    for f in glob.glob(os.path.join(base, "*.yml")):
        lines = open(f).read().split("\n")
        for i, line in enumerate(lines):
            if "- run:" in line and "| tee " in line:
                assert "shell: bash" in lines[i + 1], f"{os.path.basename(f)} line {i + 1}"
