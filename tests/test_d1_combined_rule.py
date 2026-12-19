"""D1 (client letter 19 Dec, quality-v1.2): Block = (R>=1.5) and (L>=M) and [(S>=M) or (|V1-V2|>=M)].
D2: |v| <= $1,000 is effectively zero for discontinuity detection only."""
import os, sys
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import basis as B

M = Decimal(5_000_000)


def c(a, b, m=M):
    kind, ratio, blocking = B.compare(a, b, materiality=m)
    return kind, blocking


def test_one_million_versus_twenty_million_now_blocks():          # the closed loophole
    assert c(1_000_000, 20_000_000) == (B.FLAG_CHANGE, True)


def test_straddle_4_9m_vs_5_1m_does_not_flag():                    # ratio 1.04 < 1.5
    assert c(4_900_000, 5_100_000) == (None, False)


def test_zero_to_material_blocks_without_dividing_by_zero():
    assert c(0, 20_000_000) == (B.FLAG_ZERO, True)
    assert c(20_000_000, 0) == (B.FLAG_ZERO, True)


def test_both_below_m_stays_a_warning_even_at_high_ratio():
    assert c(1_000_000, 4_000_000) == (B.FLAG_WARNING_SUB_MATERIAL, False)   # L < M


def test_large_ratio_but_difference_below_m_is_a_warning():
    # L >= M, S < M, |diff| = 4M < M(5M): not blocking
    assert c(4_000_000, 8_000_000) == (B.FLAG_WARNING_SUB_MATERIAL, False)


def test_both_material_with_ratio_blocks():
    assert c(6_000_000, 12_000_000) == (B.FLAG_CHANGE, True)


def test_both_material_below_ratio_threshold_is_quiet():
    assert c(6_000_000, 8_000_000) == (None, False)


def test_negative_values_use_absolute_magnitudes():
    assert c(-1_000_000, -20_000_000) == (B.FLAG_CHANGE, True)
    assert c(-4_000_000, -8_000_000) == (B.FLAG_WARNING_SUB_MATERIAL, False)


def test_sign_reversal_between_two_material_values_keeps_its_own_flag():
    assert c(-6_000_000, 7_000_000) == (B.FLAG_SIGN, True)


def test_sign_reversal_with_one_small_side_uses_the_difference_test():
    # -2M -> +9M: L=9M >= M, S=2M < M, |diff| = 11M >= M -> blocks
    assert c(-2_000_000, 9_000_000) == (B.FLAG_CHANGE, True)
    # -1M -> +1.5M: L=1.5M < M -> warning (ratio 1.5)
    assert c(-1_000_000, 1_500_000) == (B.FLAG_WARNING_SUB_MATERIAL, False)


# ---- D2: $1,000 effective-zero tolerance ----
def test_500_to_5m_still_triggers():
    assert c(500, 5_000_000) == (B.FLAG_ZERO, True)


def test_500_to_800_does_not_trigger():
    assert c(500, 800) == (None, False)


def test_material_sign_reversal_survives_a_near_zero_side():
    assert c(-500, 5_000_000) == (B.FLAG_ZERO, True)
    assert c(5_000_000, -500) == (B.FLAG_ZERO, True)


def test_tolerance_is_for_detection_only_stored_values_untouched():
    a, b = Decimal("500"), Decimal("800")
    B.compare(a, b, materiality=M)
    assert (a, b) == (Decimal("500"), Decimal("800"))
    assert B.ZERO_TOLERANCE_USD == Decimal("1000")


def test_materiality_below_floor_never_used_for_blocking_logic():
    # default M is the $100,000 base floor
    assert B.compare(1_000_000, 20_000_000)[2] is True
    assert B.compare(50_000, 90_000)[2] is False          # both below the floor, diff < M


def test_scan_only_compares_usd_so_the_dollar_tolerance_never_touches_other_units():
    def row(v, filed, acc, unit):
        return dict(cik="9999999", taxonomy="us-gaap", tag="Revenues", unit=unit, value=Decimal(v),
                    period_start="2024-01-01", period_end="2024-12-31", filed_at=filed,
                    accession=acc, dimension_key="", form="10-K")
    shares = [row(500, "2025-02-01", "a", "shares"), row(5_000_000, "2025-06-01", "b", "shares")]
    assert len(B.scan(shares, "2026-01-01")) == 0
    usd = [row(500, "2025-02-01", "a", "USD"), row(5_000_000, "2025-06-01", "b", "USD")]
    assert len(B.scan(usd, "2026-01-01")) == 1
