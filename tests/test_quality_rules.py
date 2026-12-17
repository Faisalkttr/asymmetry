import sys, os, json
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
    # TTM = annual + ytd - prior; use 4*x style numbers so TTM == annual + 0
    rows = []
    for tag, v in ((Q.NI, ni), (Q.OCF, cfo), (Q.REV_TAGS[0], rev), (Q.CAPEX, capex),
                   (Q.SBC, sbc), (Q.EBIT, ebit)):
        rows += ttm(tag, v, v * 0.75, v * 0.75)
    rows += [inst(Q.ASSETS, 1000, "2025-12-31"), inst(Q.ASSETS, 800, "2024-12-31", "2025-02-20", "K0")]
    rows += annual_hist(Q.NI, [60, 80, 90]) + annual_hist(Q.REV_TAGS[0], [1000] * 3)   # 2022-2024 only; 2025 comes from the TTM rows
    return rows


def fs(rows):
    return FactSet(rows, ASOF)


# ---- missing is never zero ----
def test_empty_company_everything_unknown():
    out = Q.evaluate_tier1(fs([]))
    for k in ("accruals", "cfo_conversion", "fcf_conversion", "operating_margin_current",
              "operating_margin_trend", "sbc_revenue", "sbc_cfo"):
        assert out[k]["state"] == "UNKNOWN" and out[k]["value"] is None, k
    json.dumps(out)


# ---- accruals ----
def test_accruals_value_and_flags():
    a = Q.accruals(fs(base(ni=100, cfo=-50)))          # NI far above CFO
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
    a = Q.accruals(fs([r for r in base() if r["tag"] != Q.ASSETS]))
    assert a.state == "UNKNOWN"


# ---- cash conversion ----
def test_conversion_bands_and_separate_results():
    cc = Q.cash_conversion(fs(base(ni=100, cfo=130, capex=30)))
    assert abs(cc["cfo"].value - 1.3) < 1e-9 and cc["cfo"].band == "STRONG"
    assert abs(cc["fcf"].value - 1.0) < 1e-9 and cc["fcf"].band == "ADEQUATE"


def test_loss_maker_with_positive_cfo_never_gets_a_ratio():
    cc = Q.cash_conversion(fs(base(ni=-40, cfo=120)))
    assert cc["cfo"].state == "PARTIAL" and cc["cfo"].value is None
    assert "RATIO_SUPPRESSED_EARNINGS_NEGATIVE_OR_NEAR_ZERO" in cc["cfo"].flags
    assert cc["cfo"].evidence["cfo_value"] > 0


def test_near_zero_earnings_suppressed():
    cc = Q.cash_conversion(fs(base(ni=5, cfo=200, rev=1000)))   # |NI| < 1% of revenue
    assert cc["cfo"].value is None and cc["cfo"].state == "PARTIAL"


def test_capex_absent_fcf_unknown_cfo_still_computes():
    cc = Q.cash_conversion(fs([r for r in base() if r["tag"] != Q.CAPEX]))
    assert cc["fcf"].state == "UNKNOWN" and cc["cfo"].value is not None


def test_confirmed_reit_routed_out(monkeypatch):
    monkeypatch.setattr(Q, "SPECIALIST_REIT_PENDING", frozenset({"XYZ"}))
    cc = Q.cash_conversion(fs(base()), ticker="XYZ")
    assert cc["cfo"].state == "UNKNOWN" and "SPECIALIST_REIT_PENDING" in cc["cfo"].reasons
    assert Q.cash_conversion(fs(base()), ticker="INVH")["cfo"].value is not None   # candidate, unconfirmed


# ---- operating margin ----
def margin_rows(margins, concept_change_at=None):
    rows = []
    for i, m in enumerate(margins):
        y = 2022 + i
        tag = Q.REV_TAGS[0] if concept_change_at is None or y < concept_change_at else Q.REV_TAGS[1]
        rows.append(dur(tag, 1000, f"{y}-01-01", f"{y}-12-31", f"{y+1}-02-20", f"K{y}"))
        rows.append(dur(Q.EBIT, 1000 * m, f"{y}-01-01", f"{y}-12-31", f"{y+1}-02-20", f"K{y}"))
    return rows


def test_margin_trend_directions():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    up = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 0.18]) + cur))["trend"]
    assert up.band == "IMPROVING" and up.state == "AVAILABLE"
    flat = Q.operating_margin(fs(margin_rows([0.15, 0.16, 0.15, 0.16]) + cur))["trend"]
    assert flat.band == "STABLE"
    down = Q.operating_margin(fs(margin_rows([0.20, 0.18, 0.15, 0.12]) + cur))["trend"]
    assert down.band == "DETERIORATING"


def test_margin_revenue_concept_change_is_partial():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([0.10, 0.12, 0.15, 0.18], concept_change_at=2024) + cur))["trend"]
    assert t.state == "PARTIAL" and "REVENUE_CONCEPT_CHANGED" in t.flags


def test_margin_two_points_is_unknown_trend():
    cur = ttm(Q.EBIT, 200, 150, 150) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([0.10, 0.12]) + cur))["trend"]
    assert t.state == "UNKNOWN"


def test_margin_legs_from_different_filings_partial():
    rows = ttm(Q.EBIT, 200, 150, 150)
    rows += [dur(Q.REV_TAGS[0], 1000, "2025-01-01", "2025-12-31", "2026-02-20", "K1"),
             dur(Q.REV_TAGS[0], 750, "2026-01-01", "2026-09-30", "2026-11-01", "OTHER"),
             dur(Q.REV_TAGS[0], 750, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]
    cur = Q.operating_margin(fs(rows))["current"]
    assert cur.state == "PARTIAL" and any("same filing" in r for r in cur.reasons)


# ---- SBC ----
def test_sbc_bands_and_cfo_suppression():
    s = Q.sbc_burden(fs(base(sbc=250, rev=1000, cfo=100)))           # 25% of revenue, 250% of CFO
    assert s["revenue"].band == "HIGH" and s["cfo"].band == "HIGH"
    s2 = Q.sbc_burden(fs(base(sbc=50, rev=1000, cfo=-20)))
    assert s2["revenue"].value == 0.05 and s2["revenue"].band == "NONE"
    assert s2["cfo"].value is None and s2["cfo"].state == "PARTIAL"
    assert "RATIO_SUPPRESSED_CFO_NOT_POSITIVE_OR_NEAR_ZERO" in s2["cfo"].flags


def test_sbc_absent_is_unknown_never_zero():
    s = Q.sbc_burden(fs([r for r in base() if r["tag"] != Q.SBC]))
    assert s["revenue"].state == "UNKNOWN" and s["revenue"].value is None


def test_stale_current_figures_are_not_current():
    old = [dict(r, filed_at="2025-03-01") for r in ttm(Q.NI, 100, 0, 0)][:1]
    a = Q.accruals(fs(old))
    assert a.state == "UNKNOWN"


def test_point_in_time_later_filing_invisible():
    rows = base()
    late = [dict(r, filed_at="2027-01-01") for r in base(sbc=999)]
    out = Q.sbc_burden(FactSet(rows + late, ASOF))
    assert out["revenue"].value == 0.05


def _ni_rows(order_flip):
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),      # 9-month YTD
            dur(Q.NI, 30, "2026-07-01", "2026-09-30", "2026-11-01", "Q3"),      # discrete Q3, same end
            dur(Q.NI, 60, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P"),
            dur(Q.NI, 25, "2025-07-01", "2025-09-30", "2025-11-01", "Q3P")]
    return rows[:1] + rows[3:] + ([rows[2], rows[1]] if order_flip else [rows[1], rows[2]])


def test_ttm_ignores_discrete_quarter_whatever_the_row_order():
    for flip in (False, True):
        o, why, parts = FactSet(_ni_rows(flip), ASOF).ttm(Q.NI)
        assert why is None and float(o.value) == 110.0, (flip, why)      # 100 + 70 - 60
        assert [p.period_start for p in parts] == ["2025-01-01", "2026-01-01", "2025-01-01"]


def test_sbc_cfo_without_revenue_is_computed_but_partial():
    rows = [r for r in base() if r["tag"] not in Q.REV_TAGS]
    s = Q.sbc_burden(fs(rows))
    assert s["cfo"].state == "PARTIAL" and abs(s["cfo"].value - 50 / 130) < 1e-9
    assert "near-zero" in s["cfo"].reasons[0]


def test_tier1_coverage_summary_counts_and_examples():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "mq", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs", "measure_quality_tier1.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    good = Q.evaluate_tier1(fs(base()))
    empty = Q.evaluate_tier1(fs([]))
    counts, reasons, flags, bands, examples = m.summarise({"AAA": good, "BBB": empty, "CCC": empty})
    assert sum(counts["accruals"].values()) == 3
    assert counts["sbc_revenue"]["UNKNOWN"] == 2 and counts["sbc_revenue"]["AVAILABLE"] == 1
    assert examples["sbc_revenue"]["UNKNOWN"] == ["BBB", "CCC"]
    assert not any(k not in m.STATES for f in m.FACTORS for k in counts[f])


def test_ttm_prior_leg_tolerates_52_53_week_year_drift():
    rows = [dur(Q.NI, 100, "2025-01-05", "2026-01-03", "2026-02-20", "K"),         # 52w+1: 363 days
            dur(Q.NI, 70, "2026-01-04", "2026-10-03", "2026-11-01", "Q3"),          # 273 days
            dur(Q.NI, 60, "2025-01-05", "2025-10-04", "2025-11-01", "Q3P")]         # 273 days, 1 day later end
    o, why, _ = FactSet(rows, "2026-12-15").ttm(Q.NI)
    assert why is None and float(o.value) == 110.0
    rows2 = [dict(r) for r in rows]
    rows2[2] = dur(Q.NI, 60, "2025-02-20", "2025-10-04", "2025-11-01", "Q3P")      # starts 46 days off: no match
    o2, why2, _ = FactSet(rows2, "2026-12-15").ttm(Q.NI)
    assert o2 is None and why2 == "prior_ytd_missing"


def test_ttm_diagnosis_reports_what_it_found():
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3")]
    d = Q.ttm_diagnosis(FactSet(rows, "2026-12-15"), Q.NI)
    assert d["annual"][1] == "2025-12-31" and d["ytd"][1] == "2026-09-30"
    assert Q.ttm_diagnosis(FactSet(base(), "2026-12-15"), Q.NI) is None


# ---- determinism and stub safety (dev review, 17 Dec) ----
def _messy_company():
    """Quarter and YTD sharing end dates, amended duplicates, 53-week-style drift, instants."""
    rows = base()
    rows += _ni_rows(False)                                           # NI with discrete quarters
    rows += [dur(Q.EBIT, 40, "2026-07-01", "2026-09-30", "2026-11-01", "Q3"),            # discrete quarter
             dur(Q.EBIT, 40, "2026-07-01", "2026-09-30", "2026-11-05", "Q3A"),            # amendment, later
             dur(Q.NI, 71, "2026-01-01", "2026-09-30", "2026-11-05", "Q3A")]              # amended YTD
    return rows


def test_shuffle_invariance_byte_identical_output():
    import random
    rows = _messy_company()
    ref = json.dumps(Q.evaluate_tier1(FactSet(rows, ASOF), "T"), sort_keys=True, default=str)
    from asymx.engines import survival_rules as R
    ref_s = json.dumps(R.interest_coverage(FactSet(rows, ASOF)).to_dict(), sort_keys=True, default=str)
    rng = random.Random(17)
    for _ in range(40):
        shuffled = rows[:]
        rng.shuffle(shuffled)
        assert json.dumps(Q.evaluate_tier1(FactSet(shuffled, ASOF), "T"), sort_keys=True, default=str) == ref
        assert json.dumps(R.interest_coverage(FactSet(shuffled, ASOF)).to_dict(), sort_keys=True, default=str) == ref_s


def test_predecessor_successor_stub_pair_does_not_bridge():
    # fresh-start boundary: predecessor Jan 1-Mar 15, successor Mar 16-Sep 30 (199 days): neither is a prior YTD
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(Q.NI, 10, "2025-01-01", "2025-03-15", "2025-11-01", "PRE"),
            dur(Q.NI, 50, "2025-03-16", "2025-09-30", "2025-11-01", "SUCC")]
    o, why, _ = FactSet(rows, "2026-12-15").ttm(Q.NI)
    assert o is None and why == "prior_ytd_missing"


def test_stub_shadowed_by_full_period_is_never_the_prior_leg():
    full = dur(Q.NI, 60, "2025-01-01", "2025-09-30", "2025-11-01", "FULL")       # 273 days
    stub = dur(Q.NI, 59, "2025-01-05", "2025-09-30", "2025-11-01", "STUB")       # 269 days, starts later
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3")]
    o, why, parts = FactSet(rows + [stub, full], "2026-12-15").ttm(Q.NI)
    assert why is None and parts[2].accession == "FULL" and float(o.value) == 110.0
    # stub alone is not shadowed by anything, so ordinary 52/53-week tolerance applies
    o2, why2, parts2 = FactSet(rows + [stub], "2026-12-15").ttm(Q.NI)
    assert why2 is None and parts2[2].accession == "STUB"


def test_margin_levels_and_both_periods_negative():
    cur = ttm(Q.EBIT, -50, -37.5, -37.5) + ttm(Q.REV_TAGS[0], 1000, 750, 750)
    t = Q.operating_margin(fs(margin_rows([-0.19, -0.28, -0.12]) + cur))["trend"]
    assert t.band == "IMPROVING"
    assert t.evidence["both_periods_negative"] is True
    # window = last three annual points: 2023, 2024 and 2025 (the TTM rows carry the 2025 annual)
    assert abs(t.evidence["level_prior"] + 0.28) < 1e-9 and abs(t.evidence["level_current"] + 0.05) < 1e-9


def test_conversion_suppression_cause_is_recorded():
    a = Q.cash_conversion(fs(base(ni=-40, cfo=120)))["cfo"]
    assert a.evidence["suppression_cause"] == "NI_NON_POSITIVE"
    b = Q.cash_conversion(fs(base(ni=5, cfo=200, rev=1000)))["cfo"]
    assert b.evidence["suppression_cause"] == "NI_UNDER_1PCT_OF_REVENUE"
    assert Q.cash_conversion(fs(base()))["cfo"].evidence["suppression_cause"] is None


def test_reason_table_sums_to_state_counts():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "mq2", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs", "measure_quality_tier1.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    res = {"A": Q.evaluate_tier1(fs(base())), "B": Q.evaluate_tier1(fs([])),
           "C": Q.evaluate_tier1(fs([r for r in base() if r["tag"] != Q.SBC]))}
    counts = m.summarise(res)[0]
    rt = m.reason_table(res)
    for f in m.FACTORS:
        for st in ("UNKNOWN", "PARTIAL"):
            assert sum(rt[f][st].values()) == counts[f][st], (f, st)


def test_ttm_diagnosis_handles_date_objects():
    import datetime as dt
    rows = [dur(Q.NI, 100, "2025-01-01", "2025-12-31", "2026-02-20", "K"),
            dur(Q.NI, 70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3")]
    for r in rows:
        for k in ("period_start", "period_end", "filed_at"):
            if isinstance(r.get(k), str):
                r[k] = dt.date.fromisoformat(r[k])
    d = Q.ttm_diagnosis(FactSet(rows, dt.date(2026, 12, 15)), Q.NI)
    assert d["annual"][1] == "2025-12-31" and d["prior_year_durations"] == []
