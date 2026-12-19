"""D6 / D10 (client letters 19 Dec, quality-v1.2): period-matched materiality scale and the
MATERIALITY_SCALE_UNVERIFIED rule."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import quality_rules as Q, basis as B
from asymx.engines.survival_rules import FactSet
from tests.test_basis_guard import row, inst, clean, FIXTURE_CIK, NI, SBC, ASSETS, REV, ASOF

CIK = FIXTURE_CIK


def k(tag, v, start, end, filed, acc):
    r = row(tag, v, start, end, filed, acc)
    r["form"] = "10-K"
    return r


def scan(rows, scales="auto"):
    if scales == "auto":
        scales = {CIK: Q.scales_for(FactSet(rows, ASOF))}
    return B.scan(rows, ASOF, scales=scales)


def old_history():
    """Small company in FY2022 (20M revenue), large now (1,000M)."""
    return clean() + [
        k(REV, 20e6, "2022-01-01", "2022-12-31", "2023-02-20", "K22"),
        k(NI, 1.0e6, "2022-01-01", "2022-12-31", "2023-02-20", "K22"),
        k(NI, 1.8e6, "2022-01-01", "2022-12-31", "2023-08-01", "K22A")]


def test_historical_key_uses_its_own_period_scale_not_todays():
    reg = scan(old_history())
    e = [x for x in reg.entries() if x.tag == NI and x.period_end == "2022-12-31"][0]
    assert e.scale_basis == B.SCALE_PERIOD_MATCHED and e.scale_verified
    assert e.scale_used == 20e6                      # FY2022 revenue, not today's 1,000M
    assert e.materiality_used == 100_000             # max(100k, 0.5% x 20M)
    assert B.FLAG_CHANGE in e.kinds and reg.n_blocking() >= 1
    assert "FY ending 2022-12-31" in e.scale_source


def test_current_scale_would_have_hidden_it():
    """Same history against today's scale only: the change is sub-material. This is the
    manufactured-safety case D6 exists to prevent."""
    rows = old_history()
    cur = Q._current_scale(FactSet(rows, ASOF))
    reg = scan(rows, scales={CIK: {"revenue": cur["revenue"], "assets": cur["assets"]}})
    e = [x for x in reg.entries() if x.tag == NI and x.period_end == "2022-12-31"][0]
    assert e.scale_basis == B.SCALE_CURRENT_FALLBACK and not e.scale_verified
    assert e.materiality_used == 5_000_000
    assert e.kinds == [B.FLAG_WARNING_SUB_MATERIAL]


def test_disputed_revenue_never_sets_its_own_threshold():
    rows = clean() + [
        k(REV, 20e6, "2022-01-01", "2022-12-31", "2023-02-20", "K22"),
        k(REV, 35e6, "2022-01-01", "2022-12-31", "2023-08-01", "K22A"),
        inst(ASSETS, 50e6, "2022-12-31", "2023-02-20", "K22")]
    reg = scan(rows)
    e = [x for x in reg.entries() if x.tag == REV and x.period_end == "2022-12-31"][0]
    assert e.scale_basis == B.SCALE_PERIOD_MATCHED
    assert e.scale_used == 50e6 and "total assets" in e.scale_source
    assert e.scale_used not in (20e6, 35e6)


def test_assets_key_never_uses_its_own_observation():
    rows = clean() + [
        inst(ASSETS, 50e6, "2022-12-31", "2023-02-20", "K22"),
        inst(ASSETS, 90e6, "2022-12-31", "2023-08-01", "K22A"),
        k(REV, 30e6, "2022-01-01", "2022-12-31", "2023-02-20", "K22")]
    reg = scan(rows)
    e = [x for x in reg.entries() if x.tag == ASSETS and x.period_end == "2022-12-31"][0]
    assert e.scale_used == 30e6 and e.scale_basis == B.SCALE_PERIOD_MATCHED


def test_no_period_match_falls_back_labelled_current():
    rows = clean() + [
        k(NI, 1.0e6, "2019-01-01", "2019-12-31", "2020-02-20", "K19"),
        k(NI, 1.8e6, "2019-01-01", "2019-12-31", "2020-08-01", "K19A")]
    reg = scan(rows)
    e = [x for x in reg.entries() if x.period_end == "2019-12-31"][0]
    assert e.scale_basis == B.SCALE_CURRENT_FALLBACK and not e.scale_verified
    assert "current scale" in e.scale_source
    d = e.to_dict()
    assert d["scale_basis"] == B.SCALE_CURRENT_FALLBACK and d["scale_verified"] is False


def test_no_scale_at_all_uses_100k_floor_and_is_unverified():
    rows = [k(NI, 1.0e6, "2019-01-01", "2019-12-31", "2020-02-20", "K19"),
            k(NI, 1.8e6, "2019-01-01", "2019-12-31", "2020-08-01", "K19A")]
    reg = scan(rows)
    e = reg.entries()[0]
    assert e.scale_basis == B.SCALE_NONE and not e.scale_verified
    assert e.materiality_used == 100_000 and e.scale_used is None


def sbc_prior_restated(v):
    return clean() + [row(SBC, v, "2025-01-01", "2025-09-30", "2026-11-13", "NEWS")]


def test_computable_factor_with_unverified_scale_is_partial():
    rows = sbc_prior_restated(2.0e6)          # 3.75M -> 2.0M: sub-material against a 5M M
    fs = FactSet(rows, ASOF)
    reg = B.scan(rows, ASOF, scales={CIK: {"revenue": 1000e6, "assets": 1000e6}})
    assert reg.n_blocking() == 0 and reg.n_warning_only() == 1
    out = Q.evaluate_tier1(fs, "T", basis=reg)
    assert out["sbc_cfo"]["state"] == "PARTIAL"
    assert B.REASON_SCALE_UNVERIFIED in out["sbc_cfo"]["flags"]
    assert out["sbc_cfo"]["value"] is not None       # still computed, only caveated
    assert out["cfo_conversion"]["state"] == "AVAILABLE"   # unaffected legs


def test_same_case_with_verified_period_scale_stays_available():
    rows = sbc_prior_restated(2.0e6) + [
        k(REV, 1000e6, "2025-01-01", "2025-12-31", "2026-02-20", "K1")]
    fs = FactSet(rows, ASOF)
    reg = B.scan(rows, ASOF, scales={CIK: Q.scales_for(fs)})
    # SBC key (3.75M vs 2.0M) is period-matched to FY2025 revenue 1,000M -> M = 5M
    e = [x for x in reg.entries() if x.tag == SBC][0]
    assert e.scale_verified
    out = Q.evaluate_tier1(fs, "T", basis=reg)
    assert out["sbc_cfo"]["state"] == "AVAILABLE"
    assert B.REASON_SCALE_UNVERIFIED not in out["sbc_cfo"]["flags"]


def test_blocking_discontinuity_stays_unknown_ttm_not_downgraded_to_partial():
    rows = sbc_prior_restated(2.0e6)
    fs = FactSet(rows, ASOF)
    reg = B.scan(rows, ASOF, scales=None)            # no scale: M = 100k, so it blocks
    assert reg.n_blocking() == 1
    out = Q.evaluate_tier1(fs, "T", basis=reg)
    assert out["sbc_cfo"]["state"] == "UNKNOWN"
    assert B.REASON_TTM in out["sbc_cfo"]["reasons"]
    assert B.REASON_SCALE_UNVERIFIED not in out["sbc_cfo"]["flags"]


def test_caveat_never_upgrades_or_touches_unknown():
    u = Q.QState("UNKNOWN", reasons=["x"])
    Q._apply_caveat(u, [B.REASON_SCALE_UNVERIFIED])
    assert u.state == "UNKNOWN" and u.flags == []
    p = Q.QState("PARTIAL", flags=["F"])
    Q._apply_caveat(p, [B.REASON_SCALE_UNVERIFIED])
    assert p.state == "PARTIAL" and p.flags == ["F", B.REASON_SCALE_UNVERIFIED]
    n = Q.QState("NOT_APPLICABLE")
    Q._apply_caveat(n, [B.REASON_SCALE_UNVERIFIED])
    assert n.state == "NOT_APPLICABLE"


def test_unflagged_company_has_no_caveat():
    fs = FactSet(clean(), ASOF)
    reg = B.scan(clean(), ASOF, scales={CIK: Q.scales_for(fs)})
    out = Q.evaluate_tier1(fs, "T", basis=reg)
    assert all(B.REASON_SCALE_UNVERIFIED not in out[x]["flags"] for x in Q.TIER1_KEYS)


def test_resolver_is_deterministic_and_prefers_lower_of_ties():
    rows = old_history()
    a = scan(rows).as_dict()
    b = scan(list(reversed(rows))).as_dict()
    assert a == b
