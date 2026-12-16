import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import survival_rules as R

ASOF = "2026-12-15"

def inst(tag, value, end="2026-09-30", filed="2026-11-01", acc="A1", unit="USD"):
    return dict(tag=tag, value=value, period_start=None, period_end=end, filed_at=filed,
                accession=acc, dimension_key="", unit=unit)

def dur(tag, value, start, end, filed, acc, unit="USD"):
    return dict(tag=tag, value=value, period_start=start, period_end=end, filed_at=filed,
                accession=acc, dimension_key="", unit=unit)

def fs(rows, asof=ASOF):
    return R.FactSet(rows, asof)

CASH = lambda v=100e6: inst("CashAndCashEquivalentsAtCarryingValue", v)
OCF, CAPEX = R.OCF, R.CAPEX

def ttm_rows(tag, annual, ytd, prior):
    return [dur(tag, annual, "2025-01-01", "2025-12-31", "2026-02-20", "K1"),
            dur(tag, ytd, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(tag, prior, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]

# ---------------- cash runway ----------------
def test_runway_burn_months():
    r = R.cash_runway(fs([CASH()] + ttm_rows(OCF, -120e6, -90e6, -90e6)))
    assert r["operating"].status == "TRIGGERED" and abs(r["operating"].value - 10) < 1e-6

def test_runway_long_is_cleared():
    r = R.cash_runway(fs([CASH(600e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6)))
    assert r["operating"].status == "CLEARED" and r["operating"].value == 60

def test_runway_positive_ocf_no_burn():
    r = R.cash_runway(fs([CASH()] + ttm_rows(OCF, 50e6, 30e6, 30e6)))
    assert r["operating"].status == "CLEARED" and r["operating"].value is None

def test_runway_ocf_positive_fcf_negative():
    rows = [CASH()] + ttm_rows(OCF, 10e6, 5e6, 5e6) + ttm_rows(CAPEX, 130e6, 100e6, 100e6)
    r = R.cash_runway(fs(rows))
    assert r["operating"].status == "CLEARED"
    assert r["fcf"].status == "TRIGGERED" and abs(r["fcf"].value - 100 / (120e6 / 12e6)) < 1e-6

def test_runway_missing_capex_triggered_operating_is_bound():
    r = R.cash_runway(fs([CASH()] + ttm_rows(OCF, -120e6, -90e6, -90e6)))
    assert r["fcf"].status == "TRIGGERED" and r["fcf"].missing_inputs
    assert "AT MOST" in r["fcf"].evidence["note"]

def test_runway_missing_capex_cleared_operating_is_unknown_fcf():
    r = R.cash_runway(fs([CASH()] + ttm_rows(OCF, 50e6, 30e6, 30e6)))
    assert r["fcf"].status == "UNKNOWN"

def test_runway_missing_liquidity_unknown():
    r = R.cash_runway(fs(ttm_rows(OCF, -120e6, -90e6, -90e6)))
    assert r["operating"].status == "UNKNOWN" and r["operating"].value is None

# ---------------- net debt (DESCRIPTIVE ONLY, client Decision 3) ----------------
def test_total_debt_hierarchy_no_double_count():
    rows = [inst("LongTermDebt", 500e6), inst("LongTermDebtNoncurrent", 450e6),
            inst("LongTermDebtCurrent", 50e6), inst("DebtCurrent", 50e6),
            inst("ShortTermBorrowings", 10e6),
            inst("FinanceLeaseLiabilityCurrent", 1e6), inst("FinanceLeaseLiabilityNoncurrent", 4e6)]
    total, complete, _ = R.total_debt(fs(rows))
    assert total == 515e6 and complete

def test_total_debt_debtcurrent_includes_short_term_borrowings():
    rows = [inst("LongTermDebtNoncurrent", 400e6), inst("DebtCurrent", 60e6),
            inst("ShortTermBorrowings", 10e6),
            inst("FinanceLeaseLiabilityCurrent", 0), inst("FinanceLeaseLiabilityNoncurrent", 0)]
    total, complete, _ = R.total_debt(fs(rows))
    assert total == 460e6 and complete

def test_net_debt_incomplete_is_unknown_with_lower_bound():
    """Was: strict-UNKNOWN then monkeypatched CLEARED. Client Decision 2+3:
    incomplete -> UNKNOWN carrying a lower bound; never CLEARED, never TRIGGERED."""
    st = R.net_debt(fs([CASH(100e6), inst("LongTermDebt", 150e6)]))
    assert st.status == "UNKNOWN" and st.value == 50e6
    assert st.evidence["debt_unreported"] is False
    assert "INCOMPLETE_COMPONENTS" in st.evidence["flags"]

def test_net_debt_lower_bound_never_triggers():
    """Was: TRIGGERED at 300e6. Client Decision 3 removed the net-debt trigger."""
    st = R.net_debt(fs([CASH(100e6), inst("LongTermDebt", 400e6)]))
    assert st.status != "TRIGGERED"
    assert st.value == 300e6 and "INCOMPLETE_COMPONENTS" in st.evidence["flags"]
    assert "NET_DEBT_LOWER_BOUND_EXCEEDS_CASH" in st.evidence["flags"]

def test_net_debt_complete_positive_is_descriptive_not_trigger():
    rows = [CASH(100e6), inst("LongTermDebt", 400e6), inst("ShortTermBorrowings", 0),
            inst("FinanceLeaseLiabilityCurrent", 0), inst("FinanceLeaseLiabilityNoncurrent", 0)]
    st = R.net_debt(fs(rows))
    assert st.status == "CLEARED" and st.value == 300e6   # measurement complete, not 'safe'

def test_net_debt_uses_unrestricted_cash_not_liquidity():
    rows = [CASH(100e6), inst("ShortTermInvestments", 500e6), inst("LongTermDebt", 400e6)]
    st = R.net_debt(fs(rows))
    assert st.value == 300e6
    assert st.evidence["net_debt_liquidity_basis"] == -200e6

def test_net_debt_no_debt_tags_unknown():
    assert R.net_debt(fs([CASH()])).status == "UNKNOWN"

def test_net_debt_complete_net_cash_cleared():
    rows = [CASH(300e6), inst("LongTermDebt", 100e6), inst("ShortTermBorrowings", 0),
            inst("FinanceLeaseLiabilityCurrent", 0), inst("FinanceLeaseLiabilityNoncurrent", 0)]
    st = R.net_debt(fs(rows))
    assert st.status == "CLEARED" and st.value == -200e6

# ---------------- dilution ----------------
B = R.BASIC

def sh(end_year, value, acc="K26", filed="2026-02-20"):
    return dur(B, value, f"{end_year}-01-01", f"{end_year}-12-31", filed, acc, unit="shares")

def shq(value, end, start, acc, filed):
    return dur(B, value, start, end, filed, acc, unit="shares")

def q3_pair(cur, prior, acc="Q3", filed="2026-11-01"):
    return [shq(cur, "2026-09-30", "2026-07-01", acc, filed),
            shq(prior, "2025-09-30", "2025-07-01", acc, filed)]

def test_one_year_over_10pct_is_watch_not_trigger():
    st = R.dilution(fs(q3_pair(115e6, 100e6)), 1)
    assert st.status == "CLEARED" and st.band == "WATCH" and abs(st.value - 0.15) < 1e-9

def test_one_year_small_is_none():
    st = R.dilution(fs(q3_pair(105e6, 100e6)), 1)
    assert st.status == "CLEARED" and st.band == "NONE"

def test_current_share_data_staleness_150_200():
    rows = q3_pair(105e6, 100e6)
    mid = R.dilution(fs(rows, asof="2027-03-09"), 1)
    assert mid.status == "CLEARED" and "SHARE_DATA_STALE_WARNING" in mid.evidence["flags"]
    old = R.dilution(fs(rows, asof="2027-04-29"), 1)
    assert old.status == "UNKNOWN"

def test_annual_data_alone_is_stale_for_current_one_year():
    assert R.dilution(fs([sh(2025, 112e6), sh(2024, 100e6)]), 1).status == "UNKNOWN"

def test_annualized_bands():
    def go(final):
        rows = [sh(2025, final), sh(2024, 100e6), sh(2023, 100e6)]
        return R.dilution(fs(rows), 2)
    none, watch = go(100e6 * 1.04 ** 2), go(100e6 * 1.08 ** 2)
    high, severe = go(100e6 * 1.12 ** 2), go(100e6 * 1.21 ** 2)
    assert (none.status, none.band) == ("CLEARED", "NONE")
    assert (watch.status, watch.band) == ("CLEARED", "WATCH")
    assert (high.status, high.band) == ("TRIGGERED", "HIGH")
    assert (severe.status, severe.band) == ("TRIGGERED", "SEVERE")
    assert abs(high.value - 0.12) < 1e-9 and abs(high.evidence["annualized"] - 0.12) < 1e-9

def test_within_filing_156x_is_severe_not_quarantined():
    """Client Decision 1: 1.5x check OFF for within-filing multi-year."""
    rows = [sh(2025, 100e6 * 1.5625), sh(2024, 100e6), sh(2023, 100e6)]
    st = R.dilution(fs(rows), 2)
    assert st.status == "TRIGGERED" and st.band == "SEVERE"
    assert "EXTREME_DILUTION_REVIEW" in st.evidence["flags"]

def test_three_year_horizon_annualized():
    rows = [sh(2025, 130e6), sh(2024, 110e6), sh(2023, 105e6), sh(2022, 100e6)]
    st = R.dilution(fs(rows), 3)
    assert abs(st.value - (1.3 ** (1 / 3) - 1)) < 1e-9 and st.band == "WATCH"

def test_dilution_later_filing_invisible_before_filed():
    rows = [sh(2025, 112e6), sh(2024, 100e6), sh(2023, 100e6),
            sh(2026, 300e6, acc="K27", filed="2027-02-20"), sh(2025, 150e6, acc="K27", filed="2027-02-20")]
    assert R.dilution(fs(rows), 2).evidence["source_accession"] == "K26"

def test_dilution_pairs_never_mix_filings():
    rows = [sh(2025, 112e6, acc="K26"), sh(2024, 100e6, acc="K25", filed="2025-02-20")]
    assert R.dilution(fs(rows), 2).status == "UNKNOWN"

def test_split_restated_comparatives_same_filing():
    st = R.dilution(fs([sh(2025, 202e6), sh(2024, 200e6), sh(2023, 198e6)]), 2)
    assert st.status == "CLEARED" and st.band == "NONE"

def test_share_discontinuity_is_unknown_verify():
    st = R.dilution(fs(q3_pair(300e6, 100e6)), 1)
    assert st.status == "UNKNOWN" and st.band == "VERIFY"
    assert "SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION" in st.evidence["flags"]
    rev = R.dilution(fs(q3_pair(30e6, 100e6)), 1)
    assert rev.status == "UNKNOWN" and rev.band == "VERIFY"

def test_dilution_old_history_unknown():
    old = [dur(B, 100e6, "2022-01-01", "2022-12-31", "2023-02-20", "K23", "shares"),
           dur(B, 90e6, "2021-01-01", "2021-12-31", "2023-02-20", "K23", "shares")]
    assert R.dilution(fs(old), 1).status == "UNKNOWN"

def test_dilution_absent_unknown():
    assert R.dilution(fs([]), 1).status == "UNKNOWN"

def test_assessment_fields_and_fallback_to_two_year():
    rows = [sh(2025, 110e6), sh(2024, 100e6), sh(2023, 100e6)] + q3_pair(104e6, 100e6)
    a = R.dilution_assessment(fs(rows))
    e = a.evidence
    assert a.status in ("CLEARED", "TRIGGERED") and e["measurement_period_years"] == 2
    assert e["dilution_3y"] is None and e["dilution_2y"] is not None and e["dilution_1y"] is not None
    assert e["share_basis"] == "basic_weighted_average" and e["source_accession"] == "K26"
    assert e["one_year_basis"] == "weighted_average_basic_quarterly_yoy"
    assert abs(e["annualized_dilution"] - (1.1 ** 0.5 - 1)) < 1e-9

def test_assessment_one_year_watch_with_no_multi_year_stays_unknown_watch():
    a = R.dilution_assessment(fs(q3_pair(115e6, 100e6)))
    assert a.status == "UNKNOWN" and a.band == "WATCH" and a.evidence["annualized_dilution"] is None

def test_assessment_watch_never_escalates_to_trigger():
    rows = [sh(2025, 100e6), sh(2024, 100e6), sh(2023, 100e6)] + q3_pair(115e6, 100e6)
    a = R.dilution_assessment(fs(rows))
    assert a.status == "CLEARED" and a.band == "WATCH"

def test_assessment_discontinuity_wins():
    a = R.dilution_assessment(fs(q3_pair(300e6, 100e6)))
    assert a.status == "UNKNOWN" and a.band == "VERIFY"

# ---------------- post-filing issuance ----------------
def test_post_filing_issuance_cases():
    bs = inst("CommonStockSharesOutstanding", 100e6, end="2026-09-30", unit="shares")
    cv = lambda v: inst("EntityCommonStockSharesOutstanding", v, end="2026-10-25", unit="shares")
    ok = R.post_filing_issuance(fs([bs, cv(105e6)]))
    assert (ok.status, ok.band) == ("CLEARED", "NONE")
    warn = R.post_filing_issuance(fs([bs, cv(115e6)]))
    assert (warn.status, warn.band) == ("CLEARED", "WATCH")
    big = R.post_filing_issuance(fs([bs, cv(300e6)]))
    assert (big.status, big.band) == ("UNKNOWN", "VERIFY") and big.evidence["flags"]
    assert R.post_filing_issuance(fs([bs])).status == "UNKNOWN"

# ---------------- financing dependency ----------------
def test_financing_dependency_triggered_and_cleared():
    rows = [CASH(100e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) + [inst("DebtCurrent", 0)]
    st = R.financing_dependency(fs(rows))
    assert st.status == "TRIGGERED" and abs(st.value - 1.3) < 1e-9
    rows = [CASH(500e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "CLEARED"

def test_financing_dependency_lower_bound_never_clears():
    rows = [CASH(500e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "UNKNOWN"
    rows = [CASH(50e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "TRIGGERED"

def test_financing_dependency_missing_debt_info_unknown():
    rows = [CASH(500e6)] + ttm_rows(OCF, 50e6, 30e6, 30e6)
    assert R.financing_dependency(fs(rows)).status == "UNKNOWN"

def _burner(cash):
    return [CASH(cash)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) + [inst("DebtCurrent", 0)]

def test_financing_low_liquidity_does_not_escape_trigger():
    st = R.financing_dependency(fs(_burner(900_000)))
    assert st.status == "TRIGGERED" and st.value is None and st.evidence["ratio"] is None
    assert "LOW_LIQUIDITY_DENOMINATOR" in st.evidence["flags"]
    assert st.evidence["fcf_shortfall"] == 130e6 and st.evidence["liquidity"] == 900_000
    assert st.evidence["shortfall_basis"] == "trailing_12m_proxy"

def test_financing_low_liquidity_no_shortfall_is_not_cleared():
    rows = [CASH(500_000)] + ttm_rows(OCF, 50e6, 30e6, 30e6) + ttm_rows(CAPEX, 1e6, 1e6, 1e6) + [inst("DebtCurrent", 0)]
    st = R.financing_dependency(fs(rows))
    assert st.status == "UNKNOWN" and "LOW_LIQUIDITY_DENOMINATOR" in st.evidence["flags"]

def test_financing_at_floor_computes_ratio():
    st = R.financing_dependency(fs(_burner(1_000_000)))
    assert st.evidence["ratio"] == 130.0 and st.status == "TRIGGERED"

def test_financing_dependency_zero_liquidity_json_safe():
    rows = [CASH(0)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) + [inst("DebtCurrent", 0)]
    st = R.financing_dependency(fs(rows))
    assert st.status == "TRIGGERED" and st.value is None
    json.dumps(st.to_dict(), allow_nan=False)

def test_all_absent_unknown_and_json_safe():
    f = fs([])
    out = [R.net_debt(f), R.financing_dependency(f), R.post_filing_issuance(f)]
    out += list(R.cash_runway(f).values()) + [R.dilution_assessment(f)]
    for st in out:
        assert st.status == "UNKNOWN" and st.value is None
        json.dumps(st.to_dict(), allow_nan=False)

def test_future_dated_typo_fact_is_ignored():
    good = inst("EntityCommonStockSharesOutstanding", 100e6, end="2026-10-25", filed="2026-11-01", unit="shares")
    typo = inst("EntityCommonStockSharesOutstanding", 999e6, end="2034-03-05", filed="2026-11-02", acc="T", unit="shares")
    f = fs([good, typo])
    got, _ = f.instant("EntityCommonStockSharesOutstanding", "shares")
    assert got.value == 100e6
    only = fs([typo])
    assert only.instant("EntityCommonStockSharesOutstanding", "shares")[0] is None
    ok = inst("EntityCommonStockSharesOutstanding", 5, end="2026-11-03", filed="2026-11-01", unit="shares")
    assert fs([ok]).instant("EntityCommonStockSharesOutstanding", "shares")[0].value == 5
