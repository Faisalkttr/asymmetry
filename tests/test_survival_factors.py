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
    # TTM OCF = -120 + -90 - -90 = -120M -> burn 10M/month; liquidity 100M -> 10 months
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


# ---------------- net debt ----------------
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


def test_net_debt_missing_components_are_not_zero(monkeypatch):
    rows = [CASH(100e6), inst("LongTermDebt", 150e6)]
    st = R.net_debt(fs(rows))
    assert st.status == "UNKNOWN" and st.evidence["debt_unreported"]      # strict mode: no CLEARED
    monkeypatch.setattr(R, "STRICT_MINOR_DEBT_COMPONENTS", False)
    assert R.net_debt(fs(rows)).status == "CLEARED"


def test_net_debt_lower_bound_can_trigger():
    st = R.net_debt(fs([CASH(100e6), inst("LongTermDebt", 400e6)]))
    assert st.status == "TRIGGERED" and st.value == 300e6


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


def test_dilution_one_year_same_filing():
    rows = [sh(2025, 112e6), sh(2024, 100e6)]
    st = R.dilution(fs(rows), 1)
    assert st.status == "TRIGGERED" and abs(st.value - 0.12) < 1e-9


def test_dilution_one_year_cleared():
    st = R.dilution(fs([sh(2025, 105e6), sh(2024, 100e6)]), 1)
    assert st.status == "CLEARED"


def test_dilution_two_and_three_year_horizons():
    rows = [sh(2025, 130e6), sh(2024, 110e6), sh(2023, 105e6), sh(2022, 100e6)]
    f = fs(rows)
    assert R.dilution(f, 3).status == "TRIGGERED" and abs(R.dilution(f, 3).value - 0.30) < 1e-9
    assert R.dilution(f, 2).value == 130 / 105 - 1


def test_dilution_summary_falls_back_to_two_year_and_unknown():
    s = R.dilution_summary(fs([sh(2025, 110e6), sh(2024, 100e6), sh(2023, 100e6)]))
    assert s["multi_year"].evidence["horizon_years"] == 2
    s = R.dilution_summary(fs([sh(2025, 110e6), sh(2024, 100e6)]))
    assert s["multi_year"].status == "UNKNOWN"


def test_dilution_later_filing_invisible_before_filed():
    rows = [sh(2025, 112e6), sh(2024, 100e6),
            sh(2026, 200e6, acc="K27", filed="2027-02-20"), sh(2025, 190e6, acc="K27", filed="2027-02-20")]
    st = R.dilution(fs(rows), 1)
    assert st.evidence["latest"]["accession"] == "K26"


def test_dilution_split_restated_comparatives_same_filing():
    # a 2:1 split is already reflected in both years of the SAME filing: no false dilution
    st = R.dilution(fs([sh(2025, 202e6), sh(2024, 200e6)]), 1)
    assert st.status == "CLEARED" and st.value < 0.02


def test_dilution_stale_unknown():
    old = [dur(B, 100e6, "2022-01-01", "2022-12-31", "2023-02-20", "K23", "shares"),
           dur(B, 90e6, "2021-01-01", "2021-12-31", "2023-02-20", "K23", "shares")]
    assert R.dilution(fs(old), 1).status == "UNKNOWN"


def test_dilution_large_change_flagged_not_hidden():
    st = R.dilution(fs([sh(2025, 300e6), sh(2024, 100e6)]), 1)
    assert st.status == "TRIGGERED" and "LARGE_CHANGE_VERIFY_MERGER_OR_CLASS_CHANGE" in st.evidence["flags"]


def test_dilution_absent_unknown():
    assert R.dilution(fs([]), 1).status == "UNKNOWN"


# ---------------- post-filing issuance ----------------
def test_post_filing_issuance_cases():
    bs = inst("CommonStockSharesOutstanding", 100e6, end="2026-09-30", unit="shares")
    cv = lambda v: inst("EntityCommonStockSharesOutstanding", v, end="2026-10-25", unit="shares")
    assert R.post_filing_issuance(fs([bs, cv(105e6)])).status == "CLEARED"
    assert R.post_filing_issuance(fs([bs, cv(115e6)])).status == "TRIGGERED"
    big = R.post_filing_issuance(fs([bs, cv(300e6)]))
    assert big.status == "UNKNOWN" and big.evidence["flags"]
    assert R.post_filing_issuance(fs([bs])).status == "UNKNOWN"


# ---------------- financing dependency ----------------
def test_financing_dependency_triggered_and_cleared():
    rows = [CASH(100e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) \
        + [inst("DebtCurrent", 0)]
    st = R.financing_dependency(fs(rows))
    assert st.status == "TRIGGERED" and abs(st.value - 1.3) < 1e-9
    rows = [CASH(500e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) \
        + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "CLEARED"


def test_financing_dependency_lower_bound_never_clears():
    # capex missing: shortfall is only a lower bound; small -> UNKNOWN, large -> TRIGGERED
    rows = [CASH(500e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "UNKNOWN"
    rows = [CASH(50e6)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + [inst("DebtCurrent", 0)]
    assert R.financing_dependency(fs(rows)).status == "TRIGGERED"


def test_financing_dependency_missing_debt_info_unknown():
    rows = [CASH(500e6)] + ttm_rows(OCF, 50e6, 30e6, 30e6)
    assert R.financing_dependency(fs(rows)).status == "UNKNOWN"


def test_financing_dependency_zero_liquidity_json_safe():
    rows = [CASH(0)] + ttm_rows(OCF, -120e6, -90e6, -90e6) + ttm_rows(CAPEX, 10e6, 8e6, 8e6) \
        + [inst("DebtCurrent", 0)]
    st = R.financing_dependency(fs(rows))
    assert st.status == "TRIGGERED" and st.value is None
    json.dumps(st.to_dict(), allow_nan=False)


def test_all_absent_unknown_and_json_safe():
    f = fs([])
    out = [R.net_debt(f), R.financing_dependency(f), R.post_filing_issuance(f)]
    out += list(R.cash_runway(f).values()) + list(R.dilution_summary(f).values())
    for st in out:
        assert st.status == "UNKNOWN" and st.value is None
        json.dumps(st.to_dict(), allow_nan=False)
