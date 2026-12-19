"""R3: a prior-YTD leg that starts exactly on the annual period's start is same-lineage and must
not be discarded as a 'successor stub' because a longer row ends the same day (AMSC mechanism).
A genuine stub (starts after the annual start) must still be rejected.
Client's five required cases: calendar-vs-fiscal, FY-end transition, same-end-different-duration,
correct prior-YTD, PIT before/after."""
import os, sys
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines.survival_rules import FactSet

NI = "NetIncomeLoss"


def r(v, start, end, filed, acc, form="10-Q"):
    return dict(cik="9999999", taxonomy="us-gaap", tag=NI, unit="USD", value=Decimal(v),
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form=form)


def fiscal_march_rows():
    return [r(100, "2025-04-01", "2026-03-31", "2026-05-20", "K", "10-K"),      # annual
            r(70, "2026-04-01", "2026-09-30", "2026-11-05", "Q2"),               # current YTD (183d)
            r(40, "2025-04-01", "2025-09-30", "2025-11-05", "Q2P")]              # prior YTD (183d)


SHADOW = r(55, "2025-01-01", "2025-09-30", "2025-11-05", "CAL")  # 273d, ends same day, starts earlier


def ttm(rows, asof="2026-12-15"):
    return FactSet(rows, asof).ttm(NI)


def test_correct_prior_ytd_plain_case():
    o, why, parts = ttm(fiscal_march_rows())
    assert why is None and o.value == Decimal(130)          # 100 + 70 - 40


def test_same_end_different_duration_does_not_shadow_the_exact_start_leg():
    o, why, parts = ttm(fiscal_march_rows() + [SHADOW])
    assert why is None and o.value == Decimal(130)
    assert [p.accession for p in parts][-1] == "Q2P"


def test_result_is_independent_of_row_order():
    rows = fiscal_march_rows() + [SHADOW]
    a = ttm(rows)[0].value
    b = ttm(list(reversed(rows)))[0].value
    assert a == b == Decimal(130)


def test_pit_before_and_after_the_shadow_row_is_filed():
    rows = fiscal_march_rows() + [dict(SHADOW, filed_at="2026-01-10")]
    before = ttm(rows, asof="2025-12-30")     # shadow not yet filed, YTD not yet filed either
    after = ttm(rows, asof="2026-12-15")
    assert after[0].value == Decimal(130)
    assert before[0] is None and before[1] == "no_annual"      # nothing filed yet to build a TTM


def test_genuine_successor_stub_still_rejected():
    # FY-end transition: annual is calendar 2025; a stub that starts AFTER the annual start
    # (within the 7-day start tolerance) and is shadowed by a longer earlier-start row is a
    # successor stub, never a prior-year leg.
    rows = [r(100, "2025-01-01", "2025-12-31", "2026-02-20", "K", "10-K"),
            r(70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            r(10, "2025-01-05", "2025-09-30", "2025-11-01", "STUB"),
            r(55, "2024-10-01", "2025-09-30", "2025-11-01", "PRED")]
    o, why, _ = ttm(rows)
    assert o is None and why == "prior_ytd_missing"


def test_calendar_year_filer_unchanged():
    rows = [r(100, "2025-01-01", "2025-12-31", "2026-02-20", "K", "10-K"),
            r(70, "2026-01-01", "2026-09-30", "2026-11-01", "Q3"),
            r(60, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]
    o, why, _ = ttm(rows)
    assert why is None and o.value == Decimal(110)


def test_fiscal_year_filer_with_september_year_end():
    rows = [r(200, "2024-10-01", "2025-09-30", "2025-11-20", "K", "10-K"),
            r(90, "2025-10-01", "2026-06-30", "2026-08-05", "Q3"),
            r(80, "2024-10-01", "2025-06-30", "2025-08-05", "Q3P")]
    o, why, _ = ttm(rows, asof="2026-12-15")
    assert why is None and o.value == Decimal(210)
