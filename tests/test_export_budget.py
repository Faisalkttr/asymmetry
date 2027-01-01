import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import export_budget as EB

C = dict(total_rows=1_300_000, undimensioned_rows=1_200_000, dimensioned_rows=90_000,
         quarantined_rows=10_000, distinct_tags=412)


def test_formula_is_rows_x_1000_x_1_2():
    r = EB.size(C, used_bytes=0)
    assert r["estimated_egress_full"] == 1_300_000_000
    assert r["authorized_budget_full"] == 1_560_000_000
    assert r["authorized_budget_core"] == 1_440_000_000


def test_twenty_percent_of_monthly_allowance_is_reserved():
    r = EB.size(C, used_bytes=100_000_000)
    assert r["reserve_bytes"] == 1_000_000_000
    assert r["remaining_allowance"] == 4_900_000_000
    assert r["usable_headroom"] == 3_900_000_000
    assert r["decision"].startswith("FULL SCOPE FITS")


def test_when_full_scope_does_not_fit_undimensioned_has_priority():
    r = EB.size(C, used_bytes=2_200_000_000)          # headroom 1.8 GB -> core 1.44 fits, full 1.56 fits too
    r = EB.size(C, used_bytes=2_500_000_000)          # headroom 1.5 GB: core 1.44 fits, full 1.56 does not
    assert "undimensioned analytical facts first" in r["decision"]


def test_nothing_fits_within_the_reserve_rule():
    r = EB.size(C, used_bytes=3_800_000_000)
    assert r["decision"].startswith("NOTHING FITS")


def test_missing_allowance_reading_is_not_guessed():
    assert EB.size(C)["decision"] == "ALLOWANCE READING MISSING"


def test_report_is_not_an_authorisation_and_states_the_resumability_gap():
    text = EB.render(EB.size(C, used_bytes=0), "2027-01-01", resumable=False)
    assert "NOT an authorisation" in text and "NOT YET IMPLEMENTED" in text and "NEON_PAUSED=true" in text
    for n in range(1, 7):
        assert f"\n{n}. " in text


def test_count_sql_is_one_aggregate_statement():
    assert EB.COUNT_SQL.count("FROM facts_raw") == 1 and "GROUP BY" not in EB.COUNT_SQL


def test_export_workflow_has_no_default_budget():
    s = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "export_snapshot.yml")).read()
    assert "inputs.export_budget_mb" in s and "|| '400'" not in s


def test_resume_within_budget_same_ref_allowed():
    import json as _j
    from asymx import export_budget as EB
    scoped = {"total_rows": 1098620, "undimensioned_rows": 1098577,
              "dimensioned_rows": 0, "quarantined_rows": 43, "distinct_tags": 56}
    env = {"EXPORT_AUTHORIZATION_REF": "ASYM-RESET-2027-01-01", "EGRESS_BUDGET_MB": "1318.3"}
    partial = {"approval_ref": "ASYM-RESET-2027-01-01", "bytes_transferred": 70e6,
               "rows_remaining": 500000}
    assert "resume within" in EB.check_resume_authorized(env, ("core","dimensioned","quarantined"), scoped, partial)
    partial["bytes_transferred"] = 1200e6
    try:
        EB.check_resume_authorized(env, ("core","dimensioned","quarantined"), scoped, partial); assert False
    except EB.ExportNotAuthorized:
        pass
    partial = {"approval_ref": "OTHER", "bytes_transferred": 1e6, "rows_remaining": 1000}
    try:
        EB.check_resume_authorized(env, ("core","dimensioned","quarantined"), scoped, partial); assert False
    except EB.ExportNotAuthorized:
        pass


def test_delta_budget_r2_formula():
    from asymx import export_budget as EB
    b = EB.delta_budget(100000)
    assert b["provisional_estimate_bytes"] == 19_000_000
    assert b["provisional_budget_bytes"] == 28_500_000
    assert b["conservative_ceiling_bytes"] == 120_000_000
    assert "filed_at >" in EB.DELTA_COUNT_SQL and "period_end" not in EB.DELTA_COUNT_SQL
