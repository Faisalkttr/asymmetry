import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import quarterly as Q

A = "RevenueFromContractWithCustomerExcludingAssessedTax"
T = "Revenues"


def _e(val, start, end, filed, accn, form="10-Q"):
    return {"val": val, "start": start, "end": end, "filed": filed, "accn": accn,
            "form": form, "unit": "USD"}


def _cf(rows):
    by = {}
    for tag, e in rows:
        by.setdefault(tag, []).append(e)
    return {"facts": {"us-gaap": {t: {"units": {"USD": v}} for t, v in by.items()}}}


MIXED = _cf([
    (A, _e(100, "2026-01-01", "2026-03-31", "2026-05-01", "A1")),
    (A, _e(220, "2026-01-01", "2026-06-30", "2026-08-01", "A2")),
    (A, _e(330, "2026-01-01", "2026-09-30", "2026-11-01", "A3")),
    (T, _e(440, "2026-01-01", "2026-12-31", "2027-03-01", "A4", "10-K")),
    (A, _e(110, "2027-01-01", "2027-03-31", "2027-05-01", "B1")),
])


def test_mixed_tag_q4_emits_hole_and_continuity_stays_continuous():
    s = Q.quarterly_series(MIXED)
    holes = [r for r in s if r.get("source") == "concept_hole"]
    assert len(holes) == 1
    h = holes[0]
    assert h["period_start"] == "2026-10-01" and h["period_end"] == "2026-12-31"
    assert h["reason"] == "MIXED_CONCEPT_Q4"
    assert Q.continuity(s)[0] == "continuous"


def test_holes_excluded_from_counts_and_labels():
    s = Q.quarterly_series(MIXED)
    rep, pos = Q.counts(s, 1, None)
    assert rep == 4 and pos == 4          # Q1,Q2,Q3 2026 + Q1 2027; hole not counted
    for r in s:
        if r.get("source") == "concept_hole":
            assert r["value"] is None and r["fiscal_quarter"] is None


def test_genuine_missing_quarters_still_flag_discontinuity():
    cf = _cf([
        (A, _e(100, "2026-01-01", "2026-03-31", "2026-05-01", "C1")),
        (A, _e(110, "2026-04-01", "2026-06-30", "2026-08-01", "C2")),
        (A, _e(120, "2027-01-01", "2027-03-31", "2027-05-01", "C3")),
    ])
    s = Q.quarterly_series(cf)
    assert not [r for r in s if r.get("source") == "concept_hole"]
    assert Q.continuity(s)[0] == "unknown_discontinuity"
