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
