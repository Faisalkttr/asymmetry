"""D5: reported GAAP revenue is primary; commercial revenue is supplementary and UNKNOWN unless
a verified separation exists."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet
from tests.test_basis_guard import row, clean, ASOF, REV

CIK = "999"
GRANT = "GrantRevenueTest"


def fs_with(extra=()):
    return FactSet(clean() + list(extra), ASOF)


def test_reported_is_primary_and_matches_existing_revenue():
    rd = Q.revenue_definitions(fs_with())
    assert rd["reported"].state in ("AVAILABLE", "PARTIAL") and rd["reported"].value is not None
    assert rd["reported"].evidence["definition"] == Q.REVENUE_REPORTED


def test_commercial_is_unknown_without_verified_separation_never_equal_to_reported():
    rd = Q.revenue_definitions(fs_with(), cik=CIK)
    c = rd["commercial"]
    assert c.state == "UNKNOWN" and Q.REASON_NOT_SEPARABLE in c.reasons and c.value is None


def test_commercial_is_reported_less_verified_components():
    fs = fs_with()
    rep = Q.revenue_definitions(fs)["reported"].value
    # reuse the revenue rows' periods for the component so it is current and TTM-able
    base = [r for r in clean() if r["tag"] == REV]
    comp = [dict(r, tag=GRANT, value=str(float(r["value"]) * 0.1)) for r in base]
    fs2 = fs_with(comp)
    seps = {CIK: dict(component_tags=[GRANT], evidence="10-K note 2", verified="2026-12-19")}
    rd = Q.revenue_definitions(fs2, cik=CIK, separations=seps)
    c = rd["commercial"]
    assert c.state in ("AVAILABLE", "PARTIAL")
    assert abs(c.value - rep * 0.9) < 1e-6 * abs(rep)
    assert c.evidence["separation_evidence"] == "10-K note 2"


def test_missing_component_makes_commercial_unknown():
    seps = {CIK: dict(component_tags=[GRANT], evidence="e", verified="2026-12-19")}
    c = Q.revenue_definitions(fs_with(), cik=CIK, separations=seps)["commercial"]
    assert c.state == "UNKNOWN" and Q.REASON_NOT_SEPARABLE in c.reasons


def test_components_above_reported_are_unknown_not_negative():
    base = [r for r in clean() if r["tag"] == REV]
    comp = [dict(r, tag=GRANT, value=str(float(r["value"]) * 2)) for r in base]
    seps = {CIK: dict(component_tags=[GRANT], evidence="e", verified="2026-12-19")}
    c = Q.revenue_definitions(fs_with(comp), cik=CIK, separations=seps)["commercial"]
    assert c.state == "UNKNOWN" and c.value is None


def test_no_revenue_makes_both_unknown():
    rd = Q.revenue_definitions(FactSet([], ASOF), cik=CIK)
    assert rd["reported"].state == "UNKNOWN" and rd["commercial"].state == "UNKNOWN"


def test_registry_ships_empty_so_nothing_is_inferred():
    assert Q.COMMERCIAL_SEPARATIONS == {}


def test_tier1_output_carries_both_definitions_and_states_the_denominator():
    out = Q.evaluate_tier1(fs_with(), "T", cik=CIK)
    assert out["revenue_denominator"] == Q.REVENUE_REPORTED
    assert out["revenue_reported"]["state"] in ("AVAILABLE", "PARTIAL")
    assert out["revenue_commercial"]["state"] == "UNKNOWN"
    assert "revenue_commercial" not in Q.TIER1_KEYS     # supplementary: not a scored factor


def test_grant_dependence_is_dormant_without_components_and_never_flagged_without_threshold():
    out = Q.evaluate_tier1(fs_with(), "T", cik=CIK)
    g = out["grant_dependence"]
    assert g["status"] == "NOT_ASSESSED" and g["flagged"] is None and g["threshold"] is None
    base = [r for r in clean() if r["tag"] == REV]
    comp = [dict(r, tag=GRANT, value=str(float(r["value"]) * 0.25)) for r in base]
    seps = {CIK: dict(component_tags=[GRANT], evidence="e", verified="2026-12-19")}
    Q.COMMERCIAL_SEPARATIONS[CIK] = seps[CIK]
    try:
        g2 = Q.evaluate_tier1(fs_with(comp), "T", cik=CIK)["grant_dependence"]
    finally:
        Q.COMMERCIAL_SEPARATIONS.pop(CIK)
    assert g2["status"] == "MEASURED" and abs(g2["non_commercial_share"] - 0.25) < 1e-9
    assert g2["flagged"] is None and g2["threshold"] is None


def test_commercial_revenue_never_contributes_to_scoring_or_evidence_coverage():
    """Client 20 Dec: inactive until verified component data exists, and even then it must not
    feed quality scoring or evidence coverage."""
    base = [r for r in clean() if r["tag"] == REV]
    comp = [dict(r, tag=GRANT, value=str(float(r["value"]) * 0.25)) for r in base]
    without = Q.evaluate_tier1(fs_with(), "T", cik=CIK)
    Q.COMMERCIAL_SEPARATIONS[CIK] = dict(component_tags=[GRANT], evidence="e", verified="2026-12-19")
    try:
        with_comm = Q.evaluate_tier1(fs_with(comp), "T", cik=CIK)
    finally:
        Q.COMMERCIAL_SEPARATIONS.pop(CIK)
    assert with_comm["revenue_commercial"]["state"] in ("AVAILABLE", "PARTIAL")    # it IS computed
    assert with_comm["evidence_coverage"] == without["evidence_coverage"]          # but not counted
    for k in Q.TIER1_KEYS:
        assert with_comm[k]["state"] == without[k]["state"] and with_comm[k]["value"] == without[k]["value"]
    import importlib
    job = importlib.import_module("jobs.measure_quality_tier1")
    assert "revenue_commercial" not in job.FACTORS and "revenue_commercial" not in Q.TIER1_KEYS
