import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import survival_rules as R

ASOF = "2026-12-15"
Y1, Y2 = R.Y1, R.Y2


def inst(tag, value, end="2026-09-30", filed="2026-11-01", acc="A1", **kw):
    return dict(tag=tag, value=value, period_start=None, period_end=end, filed_at=filed,
                accession=acc, dimension_key="", unit="USD", **kw)


def dur(tag, value, start, end, filed, acc):
    return dict(tag=tag, value=value, period_start=start, period_end=end, filed_at=filed,
                accession=acc, dimension_key="", unit="USD")


def fs(rows, asof=ASOF):
    return R.FactSet(rows, asof)


CASH = lambda v=100e6, **k: inst("CashAndCashEquivalentsAtCarryingValue", v, **k)


def ttm_rows(tag, annual, ytd, prior):
    return [dur(tag, annual, "2025-01-01", "2025-12-31", "2026-02-20", "K1"),
            dur(tag, ytd, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            dur(tag, prior, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]


# ---- no missing value becomes zero / no unknown becomes cleared ----
def test_every_input_absent_is_unknown_never_cleared():
    f = fs([])
    for st in (R.current_debt_12m(f), R.maturity_24m(f), R.interest_coverage(f),
               R.convertible_exposure(f)):
        assert st.status == "UNKNOWN" and st.value is None and st.missing_inputs


def test_result_is_json_serializable_and_has_provenance():
    f = fs([CASH(), inst("DebtCurrent", 10e6)])
    d = R.current_debt_12m(f).to_dict()
    json.dumps(d)
    assert d["evidence"]["asof"] == ASOF and d["evidence"]["formula_version"] == R.FORMULA_VERSION
    assert d["evidence"]["sources"]["debt_current"]["accession"] == "A1"
    assert d["evidence"]["sources"]["debt_current"]["filed_at"] == "2026-11-01"


# ---- case 1: profitable company, near-term maturity above liquidity ----
def test_near_term_debt_above_liquidity_is_triggered():
    st = R.current_debt_12m(fs([CASH(50e6), inst("DebtCurrent", 200e6)]))
    assert st.status == "TRIGGERED" and st.value == 200e6


def test_debt_covered_by_liquidity_is_cleared_and_explicit_zero_clears():
    assert R.current_debt_12m(fs([CASH(), inst("DebtCurrent", 10e6)])).status == "CLEARED"
    assert R.current_debt_12m(fs([CASH(), inst("DebtCurrent", 0)])).status == "CLEARED"


def test_securities_count_toward_liquidity_and_missing_ones_are_flagged():
    rows = [CASH(10e6), inst("ShortTermInvestments", 200e6), inst("DebtCurrent", 100e6)]
    st = R.current_debt_12m(fs(rows))
    assert st.status == "CLEARED" and st.evidence["liquidity"] == 210e6
    assert "LIQUIDITY_MAY_BE_UNDERSTATED" in st.evidence["flags"]


def test_partial_composite_zero_cannot_clear():
    st = R.current_debt_12m(fs([CASH(), inst("LongTermDebtCurrent", 0)]))
    assert st.status == "UNKNOWN"


def test_partial_composite_lower_bound_above_liquidity_triggers():
    st = R.current_debt_12m(fs([CASH(10e6), inst("LongTermDebtCurrent", 50e6)]))
    assert st.status == "TRIGGERED"


def test_schedule_alone_does_not_clear_without_short_term_borrowings():
    st = R.current_debt_12m(fs([CASH(), inst(Y1, 1e6)]))
    assert st.status == "UNKNOWN"
    st = R.current_debt_12m(fs([CASH(), inst(Y1, 1e6), inst("ShortTermBorrowings", 1e6)]))
    assert st.status == "CLEARED" and st.value == 2e6


# ---- case 7: stale data ----
def test_stale_cash_is_unknown_not_cleared():
    old = CASH(end="2025-12-31", filed="2026-02-20")
    st = R.current_debt_12m(fs([old, inst("DebtCurrent", 10e6)]))
    assert st.status == "UNKNOWN" and any("stale" in m for m in st.missing_inputs)


# ---- case 8: incomplete debt-maturity information ----
def test_24m_year_one_zero_without_year_two_is_unknown():
    st = R.maturity_24m(fs([CASH(), inst(Y1, 0)]))
    assert st.status == "UNKNOWN"


def test_24m_needs_same_filing_and_fresh_schedule():
    mixed = R.maturity_24m(fs([CASH(), inst(Y1, 1e6, acc="A1"), inst(Y2, 1e6, acc="A2")]))
    assert mixed.status == "UNKNOWN"
    stale = R.maturity_24m(fs([CASH(), inst(Y1, 1e6, end="2025-09-30", filed="2025-11-01"),
                               inst(Y2, 1e6, end="2025-09-30", filed="2025-11-01")]))
    assert stale.status == "UNKNOWN"


def test_24m_sums_both_years_against_liquidity():
    rows = [CASH(100e6), inst(Y1, 60e6), inst(Y2, 60e6), inst("ShortTermBorrowings", 0)]
    st = R.maturity_24m(fs(rows))
    assert st.status == "TRIGGERED" and st.value == 120e6
    ok = R.maturity_24m(fs([CASH(500e6), inst(Y1, 60e6), inst(Y2, 60e6),
                            inst("ShortTermBorrowings", 0)]))
    assert ok.status == "CLEARED"


# ---- TTM / duration ----
def test_ttm_is_annual_plus_ytd_minus_prior_ytd():
    f, why, parts = fs(ttm_rows("OperatingIncomeLoss", 100, 60, 50)).ttm("OperatingIncomeLoss")
    assert why is None and f.value == 110 and len(parts) == 3


def test_ttm_missing_prior_ytd_is_unknown_and_nine_months_is_not_annual():
    rows = ttm_rows("OperatingIncomeLoss", 100, 60, 50)[:2]
    f, why, _ = fs(rows).ttm("OperatingIncomeLoss")
    assert f is None and why == "prior_ytd_missing"
    only9 = [dur("OperatingIncomeLoss", 60, "2026-01-01", "2026-09-30", "2026-11-01", "Q3")]
    assert fs(only9).ttm("OperatingIncomeLoss")[0] is None


# ---- interest coverage: cases 5, 6 ----
def cov_rows(ebit, interest, debt=True):
    rows = ttm_rows("OperatingIncomeLoss", *ebit) + ttm_rows("InterestExpense", *interest)
    if debt:
        rows.append(inst("LongTermDebtNoncurrent", 500e6))
    return rows


def test_negative_ebit_with_interest_is_triggered():
    st = R.interest_coverage(fs(cov_rows((-100, -60, -50), (20, 12, 10))))
    assert st.status == "TRIGGERED" and st.value < 0


def test_healthy_coverage_cleared_with_band_and_mid_range_is_watch_not_unknown():
    st = R.interest_coverage(fs(cov_rows((500, 300, 250), (20, 12, 10))))
    assert st.status == "CLEARED" and st.evidence["band"] == "COMFORTABLE"
    watch = R.interest_coverage(fs(cov_rows((44, 27, 22), (20, 12, 10))))    # 49 / 22 = 2.2
    assert watch.status == "CLEARED" and watch.evidence["band"] == "WATCH"


def test_zero_interest_cleared_only_without_reported_debt_and_value_is_json_safe():
    zero = ttm_rows("InterestExpense", 0, 0, 0) + ttm_rows("OperatingIncomeLoss", 10, 6, 5)
    ok = R.interest_coverage(fs(zero))
    assert ok.status == "CLEARED" and ok.value is None
    json.dumps(ok.to_dict())
    with_debt = R.interest_coverage(fs(zero + [inst("LongTermDebt", 100e6)]))
    assert with_debt.status == "UNKNOWN"


def test_no_interest_tag_and_no_debt_tag_is_unknown_not_cleared():
    st = R.interest_coverage(fs(ttm_rows("OperatingIncomeLoss", 10, 6, 5)))
    assert st.status == "UNKNOWN"


def test_no_interest_tag_with_debt_is_unknown_and_reported_zero_debt_clears():
    st = R.interest_coverage(fs(ttm_rows("OperatingIncomeLoss", 10, 6, 5)
                                + [inst("LongTermDebtNoncurrent", 100e6)]))
    assert st.status == "UNKNOWN" and any("debt reported" in m for m in st.missing_inputs)
    z = R.interest_coverage(fs(ttm_rows("OperatingIncomeLoss", 10, 6, 5)
                               + [inst("LongTermDebtNoncurrent", 0), inst("DebtCurrent", 0)]))
    assert z.status == "CLEARED"


def test_interest_falls_back_to_interest_expense_debt():
    rows = ttm_rows("OperatingIncomeLoss", 500, 300, 250) + ttm_rows("InterestExpenseDebt", 20, 12, 10)
    st = R.interest_coverage(fs(rows + [inst("LongTermDebt", 1)]))
    assert st.status == "CLEARED" and st.evidence["interest_source"] == "InterestExpenseDebt"


# ---- point-in-time: no later filing contaminates an earlier evaluation ----
def test_later_filing_is_invisible_to_earlier_evaluation():
    rows = [CASH(100e6, filed="2026-11-01", acc="A1"),
            CASH(900e6, end="2026-12-31", filed="2027-02-15", acc="A9"),
            inst("DebtCurrent", 10e6)]
    st = R.current_debt_12m(fs(rows, asof="2026-12-15"))
    assert st.evidence["liquidity"] == 100e6


def test_amendment_replaces_original_only_after_it_is_filed():
    rows = [CASH(100e6, filed="2026-11-01", acc="Q"), CASH(40e6, filed="2026-12-10", acc="Q/A"),
            inst("DebtCurrent", 60e6)]
    before = R.current_debt_12m(fs(rows, asof="2026-12-05"))
    after = R.current_debt_12m(fs(rows, asof="2026-12-15"))
    assert before.status == "CLEARED" and before.evidence["liquidity"] == 100e6
    assert after.status == "TRIGGERED" and after.evidence["liquidity"] == 40e6


def test_dimensioned_and_non_usd_facts_are_ignored():
    rows = [dict(CASH(), dimension_key="seg=x"), dict(CASH(), unit="EUR")]
    assert R.liquidity(fs(rows))[0] is None


# ---- convertibles ----
def test_convertible_tags_overlap_are_not_added():
    st = R.convertible_exposure(fs([inst("ConvertibleDebt", 100), inst("ConvertibleNotesPayable", 100)]))
    assert st.status == "TRIGGERED" and st.value == 100
    assert R.convertible_exposure(fs([inst("ConvertibleDebt", 0)])).status == "CLEARED"
