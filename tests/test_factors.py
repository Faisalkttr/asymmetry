import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from decimal import Decimal
from asymx.factors import _ttm_from_quarters, _cap, FactorPoint


STARTS = {"09-30": "07-01", "06-30": "04-01", "03-31": "01-01", "12-31": "10-01"}


def _fp(v, end):
    return FactorPoint(value=Decimal(v), unit="USD", period_end=end,
                       period_start=end[:5] + STARTS[end[5:]])


def test_ttm_sums_latest_four():
    qs = [_fp(100, "2026-09-30"), _fp(90, "2026-06-30"), _fp(80, "2026-03-31"),
          _fp(70, "2025-12-31"), _fp(60, "2025-09-30")]
    t = _ttm_from_quarters(qs, "2026-12-14")
    assert t.value == Decimal(340) and t.period_end == "2026-09-30"


def test_ttm_insufficient_returns_none():
    assert _ttm_from_quarters([_fp(100, "2026-09-30")], "2026-12-14") is None


def test_cap_multiplies():
    c = _cap(Decimal("2.5"), _fp(1000, "2026-09-30"))
    assert c.value == Decimal("2500") and c.unit == "USD"


def test_ttm_rejects_gap():
    qs = [_fp(100, "2026-09-30"), _fp(90, "2026-06-30"), _fp(80, "2024-06-30"),
          _fp(70, "2023-03-31")]
    assert _ttm_from_quarters(qs, "2026-12-14") is None
