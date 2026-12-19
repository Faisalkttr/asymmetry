"""Decision A: relative materiality must actually be applied in the jobs' basis scan."""
import os, sys
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import basis as B, quality_rules as Q
from asymx.engines.survival_rules import FactSet


def rev(v, start, end, filed, acc):
    return dict(cik="9999999", taxonomy="us-gaap", tag="Revenues", unit="USD", value=Decimal(v),
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form="10-K")


def test_scales_for_reads_revenue_and_assets():
    rows = [rev("400000000", "2025-01-01", "2025-12-31", "2026-02-20", "k1"),
            dict(cik="9999999", taxonomy="us-gaap", tag="Assets", unit="USD",
                 value=Decimal("900000000"), period_start=None, period_end="2025-12-31",
                 filed_at="2026-02-20", accession="k1", dimension_key="", form="10-K")]
    sc = Q.scales_for(FactSet(rows, "2026-03-01"))
    assert sc["revenue"] == 400_000_000 and sc["assets"] == 900_000_000


def test_scales_for_missing_inputs_are_none_not_zero():
    sc = Q.scales_for(FactSet([], "2026-03-01"))
    assert (sc["revenue"], sc["assets"]) == (None, None)
    assert sc["resolver"]("Revenues", "2025-01-01", "2025-12-31")[:2] == (None, B.SCALE_NONE)


def test_relative_materiality_changes_the_threshold():
    # M = max(100k, 0.5% x 400M) = 2M. A 1.0M -> 1.8M change is sub-material at scale, but
    # would be material (blocking) against the bare $100k floor.
    rows = [rev("1000000", "2025-01-01", "2025-12-31", "2026-02-20", "k1"),
            rev("1800000", "2025-01-01", "2025-12-31", "2026-05-20", "k2")]
    assert B.scan(rows, "2026-06-01").n_blocking() == 1                  # no scales: $100k floor
    reg = B.scan(rows, "2026-06-01", scales={"9999999": {"revenue": 400_000_000.0}})
    assert reg.n_blocking() == 0 and reg.n_warning_only() == 1
    assert reg.entries()[0].materiality_used == 2_000_000
