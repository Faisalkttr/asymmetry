import sys, os
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, quarterly

needs_db = pytest.mark.skipif(not S.neon_dsn, reason="needs NEON_DSN")

DEFECT_TAGS = {
    "ShareBasedCompensation", "ResearchAndDevelopmentExpense",
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "NetIncomeLoss", "IncomeTaxExpenseBenefit",
    "InterestExpense", "Revenues",
}


def test_revenue_without_period_start_never_becomes_a_quarter():
    """'Revenues' is a revenue tag AND one of the defect tags: a fact with no start
    must be ignored by the quarterly builder."""
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100, "end": "2026-03-31", "filed": "2026-05-01", "accn": "A1"}]}}}}}
    assert quarterly.quarterly_series(cf) == []


@needs_db
def test_quarantine_count_matches_classifier():
    """The 63 defects identified by classify_duration.py are all flagged."""
    with store.conn(S.neon_dsn) as c:
        count = c.execute(
            "SELECT COUNT(*) n FROM facts_raw WHERE quarantined = TRUE").fetchone()["n"]
    assert count == 63, f"Expected 63 quarantined, got {count}"


@needs_db
def test_quarantined_tags_are_known_defects():
    with store.conn(S.neon_dsn) as c:
        tags = {r["tag"] for r in c.execute(
            "SELECT DISTINCT tag FROM facts_raw WHERE quarantined = TRUE").fetchall()}
    assert tags.issubset(DEFECT_TAGS), f"Unexpected quarantined tags: {tags - DEFECT_TAGS}"
