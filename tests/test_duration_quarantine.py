import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store


def test_quarantined_facts_not_in_quarterly_revenue():
    """Quarantined duration defects must not appear in quarterly_revenue."""
    with store.conn(S.neon_dsn) as c:
        leaked = c.execute("""
            SELECT COUNT(*) n FROM quarterly_revenue q
            JOIN facts_raw f ON f.cik = q.cik AND f.period_end = q.period_end
            WHERE f.quarantined = TRUE""").fetchone()["n"]
    assert leaked == 0, f"{leaked} quarantined facts leaked into quarterly_revenue"


def test_quarantine_count_matches_classifier():
    """The 63 defects identified by classify_duration.py are all flagged."""
    with store.conn(S.neon_dsn) as c:
        count = c.execute(
            "SELECT COUNT(*) n FROM facts_raw WHERE quarantined = TRUE").fetchone()["n"]
    assert count == 63, f"Expected 63 quarantined, got {count}"


def test_quarantined_tags_are_known_defects():
    """Only the 8 known defect tags are quarantined."""
    DEFECT_TAGS = {
        "ShareBasedCompensation", "ResearchAndDevelopmentExpense",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "NetIncomeLoss", "IncomeTaxExpenseBenefit",
        "InterestExpense", "Revenues",
    }
    with store.conn(S.neon_dsn) as c:
        tags = {r["tag"] for r in c.execute(
            "SELECT DISTINCT tag FROM facts_raw WHERE quarantined = TRUE").fetchall()}
    assert tags.issubset(DEFECT_TAGS), f"Unexpected quarantined tags: {tags - DEFECT_TAGS}"