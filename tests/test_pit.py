import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from decimal import Decimal
from asymx import pit


def _o(rid, accn, filed, val, start="2026-01-01", end="2026-03-31",
       tag="Revenues", unit="USD", dim=""):
    return dict(raw_fact_id=rid, cik="1", taxonomy="us-gaap", tag=tag, unit=unit,
                period_start=start, period_end=end, dimension_key=dim,
                accession=accn, filed_at=filed, value=Decimal(str(val)),
                fy=2026, fp="Q1", form="10-Q")


ORIGINAL = _o(1, "ACC-ORIG", "2026-05-10", 100)
AMENDED = _o(2, "ACC-AMEND", "2026-08-20", 87)


def test_asof_before_amendment_returns_original():
    sel, _ = pit.select_asof([ORIGINAL, AMENDED], "2026-06-01")
    k = pit.economic_key(ORIGINAL)
    assert sel[k]["value"] == Decimal("100")
    assert sel[k]["accession"] == "ACC-ORIG"


def test_asof_on_amendment_date_returns_amended():
    sel, _ = pit.select_asof([ORIGINAL, AMENDED], "2026-08-20")
    assert sel[pit.economic_key(AMENDED)]["value"] == Decimal("87")


def test_later_amendment_does_not_change_earlier_evaluation():
    before, _ = pit.select_asof([ORIGINAL], "2026-06-01")
    after, _ = pit.select_asof([ORIGINAL, AMENDED], "2026-06-01")
    assert before == after, "PIT reproducibility violated"


def test_both_source_observations_remain_addressable():
    obs = [ORIGINAL, AMENDED]
    sel, audit = pit.select_asof(obs, "2026-12-01")
    k = pit.economic_key(ORIGINAL)
    assert audit["keys"][k]["candidates"] == 2
    assert audit["keys"][k]["superseded"] == 1
    assert len(obs) == 2


def test_unfiled_observation_never_available():
    o = dict(ORIGINAL, filed_at=None)
    sel, _ = pit.select_asof([o], "2026-12-01")
    assert sel == {}


def test_duration_without_start_is_excluded_not_coerced():
    bad = dict(ORIGINAL, period_start=None)
    sel, audit = pit.select_asof([bad], "2026-12-01")
    assert sel == {}
    assert audit["excluded"][0]["reason"] == "DURATION_WITHOUT_START"


def test_instant_fact_without_start_is_valid():
    o = _o(3, "ACC-I", "2026-05-10", 500, start=None,
           tag="CashAndCashEquivalentsAtCarryingValue")
    sel, _ = pit.select_asof([o], "2026-12-01")
    assert len(sel) == 1


def test_unit_and_dimension_separate_economic_facts():
    a = _o(1, "A", "2026-05-10", 100)
    b = _o(2, "A", "2026-05-10", 100, unit="USD/shares")
    c = _o(3, "A", "2026-05-10", 40, dim="Segment=Cloud")
    sel, _ = pit.select_asof([a, b, c], "2026-12-01")
    assert len(sel) == 3


def test_quarter_and_ytd_are_distinct_facts():
    q = _o(1, "A", "2026-08-10", 120, start="2026-04-01", end="2026-06-30")
    h = _o(2, "A", "2026-08-10", 220, start="2026-01-01", end="2026-06-30")
    sel, _ = pit.select_asof([q, h], "2026-12-01")
    assert len(sel) == 2


def test_continuity_filter_drops_unmapped_periods():
    sel, _ = pit.select_asof([ORIGINAL], "2026-12-01")
    assert pit.filter_continuity(sel, {(2026, "Q1"): 2}) == sel
    assert pit.filter_continuity(sel, {(2025, "Q4"): 1}) == {}


def test_selection_is_order_independent():
    a, _ = pit.select_asof([ORIGINAL, AMENDED], "2026-12-01")
    b, _ = pit.select_asof([AMENDED, ORIGINAL], "2026-12-01")
    assert a == b