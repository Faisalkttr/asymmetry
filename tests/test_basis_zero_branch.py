"""Zero-branch regression (18 Dec): straddling the materiality floor is not a
zero-to-material change. Reviewer-reported defect: 4.9M vs 5.1M with M=5M blocked."""
import os, sys
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import basis as B

M5 = Decimal("5000000")


def row(tag, v, start, end, filed, acc, cik="1567900"):
    return dict(cik=cik, taxonomy="us-gaap", tag=tag, unit="USD", value=v,
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form="10-Q")


def test_straddle_of_floor_is_not_zero_change():
    kind, ratio, blocking = B.compare(4_900_000, 5_100_000, materiality=M5)
    # ratio 51/49 is below the 1.5x threshold, so no flag and no ratio is reported
    assert (kind, ratio, blocking) == (None, None, False)


def test_zero_to_material_still_blocks():
    kind, ratio, blocking = B.compare(0, 5_100_000, materiality=M5)
    assert kind == B.FLAG_ZERO and blocking is True


def test_material_to_zero_still_blocks():
    kind, ratio, blocking = B.compare(5_100_000, 0, materiality=M5)
    assert kind == B.FLAG_ZERO and blocking is True


def test_zero_to_immaterial_does_not_block():
    assert B.compare(0, 3_000) == (None, None, False)
    kind, ratio, blocking = B.compare(500, 3_000)
    assert kind == B.FLAG_WARNING_SUB_MATERIAL and blocking is False
    assert B.compare(0, 500) == (None, None, False)


def test_both_zero_is_nothing():
    assert B.compare(0, 0) == (None, None, False)


def test_sign_reversal_below_materiality_is_warning():
    kind, ratio, blocking = B.compare(-4_000, 2_000)
    assert kind == B.FLAG_WARNING_SUB_MATERIAL and blocking is False


def test_scan_straddle_creates_no_entry():
    scales = {"1567900": {"revenue": Decimal("1000000000")}}  # M = 5,000,000
    rows = [row("NetIncomeLoss", 4_900_000, "2025-01-01", "2025-09-30", "2025-11-01", "A"),
            row("NetIncomeLoss", 5_100_000, "2025-01-01", "2025-09-30", "2026-11-01", "B")]
    reg = B.scan(rows, "2026-12-18", scales=scales)
    assert len(reg) == 0


def test_scan_zero_to_material_still_entries_and_blocks():
    scales = {"1567900": {"revenue": Decimal("1000000000")}}
    rows = [row("NetIncomeLoss", 0, "2025-01-01", "2025-09-30", "2025-11-01", "A"),
            row("NetIncomeLoss", 5_100_000, "2025-01-01", "2025-09-30", "2026-11-01", "B")]
    reg = B.scan(rows, "2026-12-18", scales=scales)
    assert len(reg) == 1
    assert reg.blocking("NetIncomeLoss", "2025-01-01", "2025-09-30") == B.REASON_TTM

def test_registry_separates_blocking_from_warnings():
    rows = [row("Revenues", 10_000_000, "2024-01-01", "2024-12-31", "2025-02-01", "a1"),
            row("Revenues", 0, "2024-01-01", "2024-12-31", "2025-06-01", "a2"),
            row("NetIncomeLoss", 500, "2024-01-01", "2024-12-31", "2025-02-01", "b1"),
            row("NetIncomeLoss", 3_000, "2024-01-01", "2024-12-31", "2025-06-01", "b2")]
    reg = B.scan(rows, "2026-01-01")
    assert len(reg) == reg.n_blocking() + reg.n_warning_only()
    assert reg.n_blocking() >= 1 and reg.n_warning_only() >= 1
