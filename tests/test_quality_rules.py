import sys, os, json
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet

ASOF = "2026-12-15"


def dur(tag, v, s, e, filed, acc):
    return dict(tag=tag, value=v, period_start=s, period_end=e, filed_at=filed,
                accession=acc, dimension_key="", unit="USD")


def inst(tag, v, e, filed="2026-02-20", acc="K"):
    return dict(tag=tag, value=v, period_start=None, period_end=e, filed_at=filed,
                accession=acc, dimension_key="", unit="USD")


def ttm(tag, annual, ytd, prior):
    return [dur(tag, annual, "2025-01-01", "2025-12-31", "2026-02-20", "K1"),
            dur(tag, ytd, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(tag, prior, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]


def annual_hist(tag, vals, filed_acc="K"):
    return [dur(tag, v, f"{y}-01-01", f"{y}-12-31", f"{y+1}-02-20", f"{filed_acc}{y}")
            for y, v in zip(range(2022, 2022 + len(vals)), vals)]


def base(ni=100, cfo=130, rev=1000, capex=30, sbc=50, ebit=200):
    rows = []
    for tag, v in ((Q.NI, ni), (Q.OCF, cfo), (Q.REV_TAGS[0], rev), (Q.CAPEX, capex),
                   (Q.SBC, sbc), (Q.EBIT, ebit)):
        rows += ttm(tag, v, v * 0.75, v * 0.75)
    rows += [inst(Q.ASSETS, 1000, "2025-12-31"), inst(Q.ASSETS, 800, "2024-12-31", "2025-02-20", "K0")]
    rows += annual_hist(Q.NI, [60, 80, 90]) + annual_hist(Q.REV_TAGS[0], [1000] * 3)
    return rows


def fs(rows):
    return FactSet(rows, ASOF)


def margin_rows(margins, concept_change_at=None):
    rows = []
    for i, m in enumerate(margins):
        y = 2022 + i
        tag = Q.REV_TAGS[0] if concept_change_at is None or y < concept_change_at else Q.REV_TAGS[1]
        rows.append(dur(tag, 1000, f"{y}-01-01", f"{y}-12-31", f"{y+1}-02-20", f"K{y}"))
        rows.append(dur(Q.EBIT, 1000 * m, f"{y}-01-01", f"{y}-12-31", f"{y+1}-02-20", f"K{y}"))
    return rows


# ---- missing is never zero ----
def test_empty_company_everything_unknown():
    out = Q.evaluate_tier1(fs([]))
    for k in Q.TIER1_KEYS:
        assert out[k]["state"] == "UNKNOWN" and out[k]["value"] is None, k
        assert out[k]["calculation_valid"] is False
    json.dumps(out)


# ---- regression 1: extreme accruals suppressed, raw preserved ----
def test_regression_1_extreme_accruals_suppressed_raw_preserved():
    # Two NI annuals (2024, 2025) so two fiscal-year-ends exist and assets average 9.
    rows = ttm(Q.NI, 100, 75, 75) + ttm(Q.OCF, -50, -37, -37)
    rows += [inst(Q.ASSETS, 10, "2025-12-31"), inst(Q.ASSETS, 8, "2024-12-31", "2025-02-20", "K0")]
    rows += annual_hist(Q.NI, [60, 80, 90])
    a = Q.accruals(fs(rows))                       # (100 - -50) / 9 = 16.7 > 1.0
    assert a.state == "UNKNOWN" and a.value is None
    assert "IMPLAUSIBLE_MAGNITUDE" in a.flags
    assert a.calculation_valid is True and abs(a.raw_value - 150 / 9) < 1e-9
    assert a.evidence["average_assets"] == 9
    assert a.evidence["ni"]["accession"]
    d = a.to_dict()
    assert d["interpretation_status"] == "UNKNOWN" and d["reason"] == "IMPLAUSIBLE_MAGNITUDE"


def test_accruals_value_and_flags():
    a = Q.accruals(fs(base(ni=100, cfo=-50)))
    assert a.state in ("AVAILABLE", "PARTIAL") and a.value > 0.10
    assert "HIGH_POSITIVE_ACCRUALS" in a.flags
    b = Q.accruals(fs(base(ni=100, cfo=400)))
    assert b.value < -0.10 and "LARGE_NEGATIVE_ACCRUALS_REVIEW" in b.flags
    assert "HIGH_POSITIVE_ACCRUALS" not in b.flags


def test_accruals_single_asset_point_is_partial_not_guessed():
    rows = [r for r in base() if not (r["tag"] == Q.ASSETS and r["period_end"] == "2024-12-31")]
    a = Q.accruals(fs(rows))
    assert a.state == "PARTIAL" and "ENDING_ASSETS_ONLY" in a.flags


def test_accruals_without_assets_unknown():
    assert Q.accruals(fs([r for r in base() if r["tag"] != Q.ASSETS])).state == "UNKNOWN"


# ---- regression 2: negative NI never a strong conversion band ----
def test_regression_2_negative_ni_never_strong_conversion():
    cc = Q.cash_conversion(fs(base(ni=-40, cfo=120)))
    for key in ("cfo", "fcf"):
        st = cc[key]
        assert st.state == "PARTIAL" and st.value is None and st.band == "NONE"
        assert "NEAR_ZERO_DENOMINATOR" in st.flags
        assert "RATIO_SUPPRESSED_EARNINGS_NEGATIVE_OR_NEAR_ZERO" in st.flags
        assert st.evidence["raw_numerator"] is not None
        assert st.evidence["raw_denominator"] == -40
        assert st.evidence["suppression_cause"] == "NI_NON_POSITIVE"
        assert st.evidence["ni"]["accession"]


def test_conversion_bands_and_separate_results():
    cc = Q.cash_conversion(fs(base(ni=100, cfo=130, capex=30)))
    assert abs(cc["cfo"].value - 1.3) < 1e-9 and cc["cfo"].band == "STRONG"
    assert abs(cc["fcf"].value - 1.0) < 1e-9 and cc["fcf"].band == "ADEQUATE"


def test_near_zero_earnings_suppressed():
    cc = Q.cash_conversion(fs(base(ni=5, cfo=200, rev=1000)))
    assert cc["cfo"].value is None and cc["cfo"].state == "PARTIAL"
    assert cc["cfo"].evidence["suppression_cause"] == "NI_UNDER_1PCT_OF_REVENUE"
    assert cc["cfo"].evidence["suppression_threshold"] == 10


def test_capex_absent_fcf_unknown_cfo_still_computes():
    cc = Q.cash_conversion(fs([r for r in base() if r["tag"] != Q.CAPEX]))
    assert cc["fcf"].state == "UNKNOWN" and cc["cfo"].value is not None


# ---- regression 3: near-zero or small CFO never a valid SBC/CFO band ----
def test_regression_3_near_zero_cfo_never_valid_sbc_band():
    s = Q.sbc_burden(fs(base(sbc=50, rev=1000, cfo=-20)))
    assert s["cfo"].value is None and s["cfo"].state == "PARTIAL" and s["cfo"].band == "NONE"
    assert "RATIO_SUPPRESSED_CFO_NOT_POSITIVE_OR_NEAR_ZERO" in s["cfo"].flags
    # Isolate the $1M floor: 1% of 20M revenue = 200K, so CFO 500K is above the
    # 1% test but below the meaningfulness floor. Only the floor may bind here.
    s2 = Q.sbc_burden(fs(base(sbc=2_000_000, rev=20_000_000, cfo=500_000)))
    assert s2["cfo"].value is None and s2["cfo"].state == "PARTIAL"
    assert "CFO_BELOW_MEANINGFUL_FLOOR" in s2["cfo"].flags
    assert "NEAR_ZERO_DENOMINATOR" in s2["cfo"].flags
    assert s2["cfo"].evidence["threshold_usd"] == 1_000_000
    assert s2["cfo"].evidence["threshold_pct_of_revenue"] == 200_000
    assert s2["cfo"].evidence["raw_denominator"] == 500_000
    assert s2["cfo"].raw_value == 4.0                 # raw preserved, interpretation suppressed
    assert abs(s2["revenue"].value - 0.10) < 1e-9     # revenue ratio unaffected by the CFO floor
    # The 1% test still binds on its own: CFO above $1M but under 1% of revenue.
    s3 = Q.sbc_burden(fs(base(sbc=50_000_000, rev=10_000_000_000, cfo=50_000_000)))
    assert s3["cfo"].value is None
    assert "CFO_BELOW_MEANINGFUL_FLOOR" not in s3["cfo"].flags
    assert "RATIO_SUPPRESSED_CFO_NOT_POSITIVE_OR_NEAR_ZERO" in s3["cfo"].flags


def test_sbc_bands():
    # Magnitudes in dollars: cfo must clear the $1M floor for a band to exist.
    s = Q.sbc_burden(fs(base(sbc=250_000_000, rev=1_000_000_000, cfo=1_000_000_000)))
    assert s["revenue"].band == "HIGH" and s["cfo"].band == "WATCH"


def test_sbc_absent_is_unknown_never_zero():
    s = Q.sbc_burden(fs([r for r in base() if r["tag"] != Q.SBC]))
    assert s["revenue"].state == "UNKNOWN" and s["revenue"].value is None


def test_sbc_cfo_without_revenue_is_computed_but_partial():
    # cfo above the $1M floor so the ratio is computed; revenue absent skips the near-zero test.
    rows = [r for r in base(sbc=50_000_000, cfo=1_000_000_000) if r["tag"] not in Q.REV_TAGS]
    s = Q.sbc_burden(fs(rows))
    assert s["cfo"].state == "PARTIAL" and abs(s["cfo"].value - 0.05) < 1e-9
    assert "near-zero" in s["cfo"].reasons[0]


# ---- regression 4 and 5: invested-capital gates ----
def test_regression_4_ic_below_de_minimis_cannot_classify():
    from decimal import Decimal as D
    assert Q.ic_classification_gate(None) == (False, "IC_MISSING")
    assert Q.ic_classification_gate(D(-5)) == (False, "IC_NONPOSITIVE")
    assert Q.ic_classification_gate(D(9_000_000)) == (False, "IC_BELOW_DE_MINIMIS")
    ok, why = Q.ic_classification_gate(D(11_000_000))
    assert ok and why == ""


def test_regression_5_ic_reconciliation_warning_and_unavailable():
    from decimal import Decimal as D
    assert Q.reconcile_ic(D(100), D(130))[0] == "INVESTED_CAPITAL_RECONCILIATION_WARNING"
    assert Q.reconcile_ic(D(100), D(110)) == ("OK", 0.1)
    assert Q.reconcile_ic(D(0), D(50))[0] == "RECONCILIATION_UNAVAILABLE"
    assert Q.reconcile_ic(D(100), None)[0] == "RECONCILIATION_UNAVAILABLE"


# ---- regression 6: confirmed REITs out of all seven, coverage not comparable ----
def test_regression_6_confirmed_reit_excluded_from_all_seven():
    out = Q.evaluate_tier1(fs(base()), "INVH")
    for k in Q.TIER1_KEYS:
        assert out[k]["state"] == "NOT_APPLICABLE", k
        assert "SPECIALIST_REIT_PENDING" in out[k]["flags"]
    assert out["specialist_status"] == "SPECIALIST_REIT_PENDING"
    assert out["evidence_coverage"] is None
    assert Q.cash_conversion(fs(base()), ticker="GTY")["cfo"].state == "NOT_APPLICABLE"
    normal = Q.evaluate_tier1(fs(base()), "ZZZ")
    assert normal["specialist_status"] is None and normal["evidence_coverage"] is not None


def test_reit_candidates_not_routed(monkeypatch):
    monkeypatch.setattr(Q, "SPECIALIST_REIT_PENDING", frozenset({"XYZ"}))
    assert Q.cash_conversion(fs(base()), ticker="INVH")["cfo"].value is not None
    assert Q.cash_conversion(fs(base()), ticker="XYZ")["cfo"].state == "NOT_APPLICABLE"


# ---- margin guards ----
def test_margin_trend_directions():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    up = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 0.18]) + cur))["trend"]
    assert up.band == "IMPROVING" and up.state == "AVAILABLE"
    flat = Q.operating_margin(fs(margin_rows([0.15, 0.16, 0.15, 0.16]) + cur))["trend"]
    assert flat.band == "STABLE"
    down = Q.operating_margin(fs(margin_rows([0.20, 0.18, 0.15, 0.12]) + cur))["trend"]
    assert down.band == "DETERIORATING"


def test_margin_trend_implausible_magnitude_suppressed_levels_preserved():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 12.0]) + cur))["trend"]
    assert t.state == "PARTIAL" and t.value is None and t.band == "NONE"
    assert "IMPLAUSIBLE_TREND_MAGNITUDE" in t.flags
    assert t.raw_value > 100_000 and t.evidence["level_current"] == 12.0


def test_unusual_margin_level_flagged_below_guard():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 1.5]) + cur))["trend"]
    assert t.band == "IMPROVING" and "UNUSUAL_MARGIN_LEVEL" in t.flags


def test_margin_revenue_concept_change_is_partial():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 0.18], concept_change_at=2024) + cur))["trend"]
    assert t.state == "PARTIAL" and "REVENUE_CONCEPT_CHANGED" in t.flags


def test_margin_two_points_is_unknown_trend():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    assert Q.operating_margin(fs(margin_rows([0.10, 0.12]) + cur))["trend"].state == "UNKNOWN"


def test_margin_levels_and_both_periods_negative():
    cur = ttm(Q.EBIT, -50, -37.5, -37.5) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([-0.19, -0.28, -0.12]) + cur))["trend"]
    assert t.band == "IMPROVING" and t.evidence["both_periods_negative"] is True
    assert abs(t.evidence["level_prior"] + 0.28) < 1e-9 and abs(t.evidence["level_current"] + 0.05) < 1e-9


# ---- staleness, PIT, determinism ----
def test_stale_current_figures_are_not_current():
    old = [dict(r, filed_at="2025-03-01") for r in ttm(Q.NI, 100, 0, 0)][:1]
    assert Q.accruals(fs(old)).state == "UNKNOWN"


def test_point_in_time_later_filing_invisible():
    rows = base()
    late = [dict(r, filed_at="2027-01-01") for r in base(sbc=999)]
    assert Q.sbc_burden(FactSet(rows + late, ASOF))["revenue"].value == 0.05


def _ni_rows(order_flip):
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(Q.NI, 30, "2026-07-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(Q.NI, 60, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P"),
            dur(Q.NI, 25, "2025-07-01", "2025-09-30", "2025-11-01", "Q3P")]
    return rows[:1] + rows[3:] + ([rows[2], rows[1]] if order_flip else [rows[1], rows[2]])


def test_ttm_ignores_discrete_quarter_whatever_the_row_order():
    for flip in (False, True):
        o, why, parts = FactSet(_ni_rows(flip), ASOF).ttm(Q.NI)
        assert why is None and float(o.value) == 110.0, (flip, why)
        assert [p.period_start for p in parts] == ["2025-01-01", "2026-01-01", "2025-01-01"]


def test_ttm_prior_leg_tolerates_52_53_week_year_drift():
    rows = [dur(Q.NI, 100, "2025-01-05", "2026-01-03", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-04", "2026-10-03", "2026-11-01", "Q3"),
            dur(Q.NI, 60, "2025-01-05", "2025-10-04", "2025-11-01", "Q3P")]
    o, why, _ = FactSet(rows, "2026-12-15").ttm(Q.NI)
    assert why is None and float(o.value) == 110.0
    rows2 = [dict(r) for r in rows]
    rows2[2] = dur(Q.NI, 60, "2025-02-20", "2025-10-04", "2025-11-01", "Q3P")
    o2, why2, _ = FactSet(rows2, "2026-12-15").ttm(Q.NI)
    assert o2 is None and why2 == "prior_ytd_missing"


def test_predecessor_successor_stub_pair_does_not_bridge():
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(Q.NI, 10, "2025-01-01", "2025-03-15", "2025-11-01", "PRE"),
            dur(Q.NI, 50, "2025-03-16", "2025-09-30", "2025-11-01", "SUCC")]
    o, why, _ = FactSet(rows, "2026-12-15").ttm(Q.NI)
    assert o is None and why == "prior_ytd_missing"


def test_shuffle_invariance_byte_identical_output():
    import random
    rows = base() + _ni_rows(False)
    ref = json.dumps(Q.evaluate_tier1(FactSet(rows, ASOF), "T"), sort_keys=True, default=str)
    rng = random.Random(17)
    for _ in range(40):
        shuffled = rows[:]
        rng.shuffle(shuffled)
        assert json.dumps(Q.evaluate_tier1(FactSet(shuffled, ASOF), "T"),
                          sort_keys=True, default=str) == ref


def test_ttm_diagnosis_reports_what_it_found():
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3")]
    d = Q.ttm_diagnosis(FactSet(rows, "2026-12-15"), Q.NI)
    assert d["annual"][1] == "2025-12-31" and d["ytd"][1] == "2026-09-30"
    assert Q.ttm_diagnosis(FactSet(base(), "2026-12-15"), Q.NI) is None


# ---- regression 7, 8, 9 ----
def test_regression_7_missing_values_remain_unknown():
    out = Q.evaluate_tier1(fs([r for r in base() if r["tag"] == Q.ASSETS]))
    for k in ("accruals", "cfo_conversion", "operating_margin_current"):
        assert out[k]["state"] in ("UNKNOWN", "PARTIAL")


def test_regression_8_all_seven_carry_provenance():
    out = Q.evaluate_tier1(fs(base()))
    probes = [("accruals", "ni"), ("accruals", "cfo"),
              ("cfo_conversion", "ni"), ("cfo_conversion", "cfo"),
              ("operating_margin_current", "ebit"), ("operating_margin_current", "revenue"),
              ("sbc_revenue", "sbc"), ("sbc_cfo", "cfo")]
    for key, src in probes:
        ev = out[key]["evidence"][src]
        assert ev["accession"] and ev["filed_at"] and ev["period_end"], (key, src)
    assert all(out[k]["policy_version"] == "quality-v1.0" for k in Q.TIER1_KEYS)


def test_regression_9_policy_version_present_and_mismatch_detected():
    out = Q.evaluate_tier1(fs(base()))
    assert out["formula_version"] == "quality-v1.0"
    tampered = dict(out, policy_version="quality-v0.9")
    with pytest.raises(ValueError):
        Q.assert_same_policy(out, tampered)
    assert Q.assert_same_policy(out, dict(out)) is True


def test_reason_table_sums_to_state_counts():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "mq2", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "jobs", "measure_quality_tier1.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    res = {"A": Q.evaluate_tier1(fs(base())), "B": Q.evaluate_tier1(fs([])),
           "C": Q.evaluate_tier1(fs([r for r in base() if r["tag"] != Q.SBC]))}
    counts = m.summarise(res)[0]
    rt = m.reason_table(res)
    for f in m.FACTORS:
        for st in ("UNKNOWN", "PARTIAL"):
            assert sum(rt[f][st].values()) == counts[f][st], (f, st)
