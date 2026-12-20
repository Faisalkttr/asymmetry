"""Client 20 Dec (binding): the D3 formula is a proposed ceiling, NOT an export authorisation.
The actual budget is separately approved after the scoped COUNT is reviewed. Gate tests."""
import os, sys, json, importlib
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import export_budget as EB, store

SCOPED = dict(undimensioned_rows=1_000_000, dimensioned_rows=200_000, quarantined_rows=50_000)
FULL = ("core", "dimensioned", "quarantined")
CEIL_FULL_MB = 1_250_000 * 1000 * 1.2 / 1e6            # 1,500 MB
OK = {"EXPORT_AUTHORIZATION_REF": "client letter 21 Dec", "EGRESS_BUDGET_MB": "1500"}


def test_formula_ceiling_is_rows_times_1000_times_1_2_for_the_requested_phases():
    assert EB.proposed_ceiling(SCOPED, FULL) == 1_500_000_000
    assert EB.proposed_ceiling(SCOPED, ("core",)) == 1_200_000_000


def test_no_written_authorisation_reference_refuses():
    for ref in (None, "", "   "):
        env = dict(OK, EXPORT_AUTHORIZATION_REF=ref or "")
        with pytest.raises(EB.ExportNotAuthorized, match="EXPORT_AUTHORIZATION_REF"):
            EB.check_export_authorized(env, FULL, SCOPED)


def test_a_budget_alone_is_not_an_authorisation():
    env = {"EGRESS_BUDGET_MB": "1500"}                 # the formula's number, nobody's approval
    with pytest.raises(EB.ExportNotAuthorized):
        EB.check_export_authorized(env, FULL, SCOPED)


def test_unreviewed_sizing_refuses():
    with pytest.raises(EB.ExportNotAuthorized, match="scoped COUNT"):
        EB.check_export_authorized(OK, FULL, None)
    with pytest.raises(EB.ExportNotAuthorized, match="incomplete"):
        EB.check_export_authorized(OK, FULL, dict(undimensioned_rows=5))


@pytest.mark.parametrize("bad", ["", "abc", "0", "-5"])
def test_missing_or_invalid_budget_refuses(bad):
    with pytest.raises(EB.ExportNotAuthorized, match="EGRESS_BUDGET_MB"):
        EB.check_export_authorized(dict(OK, EGRESS_BUDGET_MB=bad), FULL, SCOPED)


def test_budget_above_the_formula_ceiling_refuses_and_core_has_its_own_ceiling():
    with pytest.raises(EB.ExportNotAuthorized, match="exceeds"):
        EB.check_export_authorized(dict(OK, EGRESS_BUDGET_MB="1500.1"), FULL, SCOPED)
    with pytest.raises(EB.ExportNotAuthorized, match="exceeds"):
        EB.check_export_authorized(OK, ("core",), SCOPED)          # 1,500 MB > core ceiling 1,200 MB


def test_valid_approval_at_or_below_the_ceiling_passes():
    assert "authorised" in EB.check_export_authorized(OK, FULL, SCOPED)
    assert EB.check_export_authorized(dict(OK, EGRESS_BUDGET_MB="900"), FULL, SCOPED)


def test_export_job_refuses_before_opening_any_database_connection(monkeypatch):
    def boom(_dsn):
        raise AssertionError("database was opened without authorisation")
    monkeypatch.setattr(store, "conn", boom)
    monkeypatch.setenv("SNAPSHOT_CUTOFF", "2026-12-01")
    monkeypatch.setenv("SCOPED_COUNT_JSON", json.dumps(SCOPED))
    monkeypatch.setenv("EGRESS_BUDGET_MB", "1500")                   # budget set, no approval ref
    monkeypatch.delenv("EXPORT_AUTHORIZATION_REF", raising=False)
    mod = importlib.import_module("jobs.export_snapshot")
    with pytest.raises(SystemExit, match="EXPORT NOT AUTHORISED"):
        mod.main()


def test_workflow_requires_the_reference_and_the_scoped_result():
    import re
    s = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows",
                          "export_snapshot.yml")).read()
    for name in ("export_authorization_ref", "scoped_count_json", "export_budget_mb"):
        block = re.search(rf"{name}:\n(?:\s+.*\n){{1,3}}", s).group(0)
        assert "required: true" in block, name
    assert "EXPORT_AUTHORIZATION_REF: ${{ inputs.export_authorization_ref }}" in s
