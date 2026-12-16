"""Duration-defect quarantine: property-based, archive-aware (recoded 2026-12-17).

DB-only checks; skipped without NEON_DSN, matching the house pattern.
The fixed 63-count assertion is gone: 12 of the 63 rows were archived on
16 Dec, so the invariant that matters is the property, plus the 51 hot count.
"""
import os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

pytestmark = pytest.mark.skipif(
    not os.environ.get("NEON_DSN"), reason="DB-only check, needs NEON_DSN")

DEFECT_TAGS = [
    "ShareBasedCompensation", "ResearchAndDevelopmentExpense",
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "NetIncomeLoss", "IncomeTaxExpenseBenefit", "InterestExpense", "Revenues",
]
HOT_EXPECTED = 51


def test_no_unquarantined_defect_rows():
    """The property: NULL-period_start defect rows may never sit unquarantined."""
    with store.conn(S.neon_dsn) as c:
        n = c.execute("""
            SELECT COUNT(*) n FROM facts_raw
            WHERE tag = ANY(%s) AND period_start IS NULL
              AND COALESCE(quarantined, FALSE) = FALSE""", (DEFECT_TAGS,)).fetchone()["n"]
    assert n == 0, f"{n} defect rows with NULL period_start are unquarantined"


def test_hot_quarantined_count_is_post_archive_expectation():
    with store.conn(S.neon_dsn) as c:
        n = c.execute(
            "SELECT COUNT(*) n FROM facts_raw WHERE quarantined = TRUE").fetchone()["n"]
    assert n == HOT_EXPECTED, (
        f"expected {HOT_EXPECTED} hot quarantined rows "
        f"(63 original - 12 archived pre-2017), got {n}")


def test_quarantined_tags_are_known_defects():
    with store.conn(S.neon_dsn) as c:
        tags = {r["tag"] for r in c.execute(
            "SELECT DISTINCT tag FROM facts_raw WHERE quarantined = TRUE").fetchall()}
    assert tags.issubset(set(DEFECT_TAGS)), f"unexpected quarantined tags: {tags - set(DEFECT_TAGS)}"


def test_quarantined_rows_never_carry_a_period_start():
    """Quarantine must not swallow legitimate duration facts."""
    with store.conn(S.neon_dsn) as c:
        n = c.execute("""
            SELECT COUNT(*) n FROM facts_raw
            WHERE quarantined = TRUE AND period_start IS NOT NULL""").fetchone()["n"]
    assert n == 0, f"{n} rows with a period_start are quarantined; quarantine is over-broad"