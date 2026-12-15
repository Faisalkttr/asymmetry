import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobs import measure_survival_coverage as m

TODAY = date(2026, 12, 15)
M12, Y2 = m.MAT + "InNextTwelveMonths", m.MAT + "InYearTwo"


def _cf(**tags):
    return {"facts": {"us-gaap": {t: {"units": {"USD": es}} for t, es in tags.items()}}}


def _e(end, accn="A1", val=1, dim=None):
    e = {"end": end, "filed": "2026-11-01", "val": val, "accn": accn}
    if dim:
        e["dim"] = dim
    return e


def test_maturity_needs_both_years_same_filing_and_recent():
    ok = _cf(**{M12: [_e("2026-09-30")], Y2: [_e("2026-09-30")]})
    assert m.maturity_full(ok, TODAY)
    only12 = _cf(**{M12: [_e("2026-09-30")]})
    assert not m.maturity_full(only12, TODAY)
    split = _cf(**{M12: [_e("2026-09-30", "A1")], Y2: [_e("2026-09-30", "A2")]})
    assert not m.maturity_full(split, TODAY)
    old = _cf(**{M12: [_e("2012-12-31")], Y2: [_e("2012-12-31")]})
    assert not m.maturity_full(old, TODAY)
    dim = _cf(**{M12: [_e("2026-09-30", dim={"x": "y"})], Y2: [_e("2026-09-30", dim={"x": "y"})]})
    assert not m.maturity_full(dim, TODAY)


def test_old_facts_count_as_ever_but_not_recent():
    s = m.tag_stats(_cf(ShortTermDebt=[_e("2012-12-31")]), "ShortTermDebt", TODAY)
    assert s["ever"] and not s["recent_plain"] and s["rows"] == 1


def test_dimension_only_is_not_usable_coverage():
    s = m.tag_stats(_cf(ConvertibleDebt=[_e("2026-09-30", dim={"i": "n"})]), "ConvertibleDebt", TODAY)
    assert not s["recent_plain"] and s["recent_dim_only"]


def test_rows_skip_facts_without_end_filed_or_numeric_value():
    es = [_e("2026-09-30"), {"filed": "2026-11-01", "val": 1}, {"end": "2026-09-30", "val": 1},
          {"end": "2026-09-30", "filed": "2026-11-01", "val": "x"}]
    assert m.tag_stats(_cf(LongTermDebt=es), "LongTermDebt", TODAY)["rows"] == 1


SURVIVAL_TAGS = {
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "ShortTermBorrowings", "LongTermDebt", "ConvertibleDebt", "ConvertibleNotesPayable",
    m.MAT + "InNextTwelveMonths", m.MAT + "InYearTwo", m.MAT + "InYearThree",
    m.MAT + "InYearFour", m.MAT + "InYearFive", m.MAT + "AfterYearFive",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent", "InterestExpenseDebt",
    "WeightedAverageNumberOfSharesOutstandingBasic",
}


def test_survival_tags_are_ingested_and_useless_tag_is_not():
    from asymx.ingest import sec
    assert len(SURVIVAL_TAGS) == 18
    assert SURVIVAL_TAGS <= sec.TAGSET, SURVIVAL_TAGS - sec.TAGSET
    assert "ShortTermDebt" not in sec.TAGSET          # 0 of 500 companies report it
    assert len(sec.TAGS) == len(sec.TAGSET), "duplicate tag in TAGS"
