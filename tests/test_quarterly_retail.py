import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import quarterly as Q

TAG = "Revenues"


def _e(val, start, end, filed, accn, form="10-Q", fy=2026, fp="Q1"):
    return {"val": val, "start": start, "end": end, "filed": filed, "accn": accn,
            "form": form, "fy": fy, "fp": fp, "unit": "USD"}


def _cf(entries):
    return {"facts": {"us-gaap": {TAG: {"units": {"USD": entries}}}}}


def test_sixteen_week_first_quarter_ladder_is_labelled_and_continuous():
    # 16/12/12/12 weeks
    s0 = "2025-02-02"
    cf = _cf([
        _e(160, s0, "2025-05-24", "2025-06-20", "Q1"),
        _e(280, s0, "2025-08-16", "2025-09-12", "H1"),
        _e(400, s0, "2025-11-08", "2025-12-05", "N9"),
        _e(520, s0, "2026-01-31", "2026-03-30", "FY", "10-K", 2025, "FY"),
    ])
    s = Q.quarterly_series(cf)
    assert [(r["fiscal_quarter"], r["value"]) for r in s] == [
        ("Q1", 160), ("Q2", 120), ("Q3", 120), ("Q4", 120)]
    assert Q.continuity(s)[0] == "continuous"


def test_twelve_week_year_derives_sixteen_week_q4_from_ytd():
    # 12/12/12/16 weeks: the nine-month YTD is 36 weeks = 252 days
    s0 = "2025-09-01"
    cf = _cf([
        _e(100, s0, "2025-11-23", "2025-12-15", "Q1"),
        _e(210, s0, "2026-02-15", "2026-03-10", "H1"),
        _e(330, s0, "2026-05-10", "2026-06-05", "N9"),
        _e(500, s0, "2026-08-30", "2026-10-10", "FY", "10-K", 2026, "FY"),
    ])
    s = Q.quarterly_series(cf)
    assert [(r["fiscal_quarter"], r["value"]) for r in s] == [
        ("Q1", 100), ("Q2", 110), ("Q3", 120), ("Q4", 170)]
    assert Q.continuity(s)[0] == "continuous"


def test_lone_mid_year_twelve_week_quarter_stays_unlabelled():
    s = Q.quarterly_series(_cf([_e(50, "2026-07-19", "2026-10-10", "2026-11-05", "A1")]))
    assert len(s) == 1 and s[0]["fiscal_quarter"] is None
    assert Q._cls(84) == "quarter" and Q._cls(112) == "quarter"
