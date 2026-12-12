import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import quarterly as Q

TAG = "Revenues"


def _e(val, start, end, filed, accn, form="10-Q", fy=2025, fp="Q1"):
    return {"val": val, "start": start, "end": end, "filed": filed, "accn": accn,
            "form": form, "fy": fy, "fp": fp, "unit": "USD"}


def _cf(entries):
    return {"facts": {"us-gaap": {TAG: {"units": {"USD": entries}}}}}


def test_comparative_does_not_overwrite_current_quarter():
    cf = _cf([
        _e(80, "2024-01-01", "2024-03-31", "2025-05-01", "A25"),   # comparative in FY25 Q1 10-Q
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A25"),   # current
        _e(320, "2024-01-01", "2024-12-31", "2025-03-01", "A24", "10-K", 2024, "FY"),
        _e(400, "2025-01-01", "2025-12-31", "2026-03-01", "A26", "10-K", 2025, "FY"),
    ])
    s = Q.quarterly_series(cf)
    by = {(r["fiscal_year"], r["fiscal_quarter"]): r for r in s if r["fiscal_quarter"]}
    assert by[(2025, "Q1")]["value"] == 100
    assert by[(2024, "Q1")]["value"] == 80


def test_derived_q4_stays_inside_its_own_fiscal_year():
    cf = _cf([
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A1"),
        _e(220, "2025-01-01", "2025-06-30", "2025-08-01", "A2"),
        _e(330, "2025-01-01", "2025-09-30", "2025-11-01", "A3"),
        _e(440, "2025-01-01", "2025-12-31", "2026-03-01", "A4", "10-K", 2025, "FY"),
    ])
    s = Q.quarterly_series(cf)
    q4 = [r for r in s if (r["fiscal_year"], r["fiscal_quarter"]) == (2025, "Q4")][0]
    assert q4["value"] == 110
    assert q4["period_start"] == "2025-10-01" and q4["period_end"] == "2025-12-31"
    assert q4["source"] == "derived_Q4"


def test_no_period_runs_backwards():
    cf = _cf([
        _e(80, "2024-01-01", "2024-03-31", "2025-05-01", "A25"),
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A25"),
        _e(300, "2024-01-01", "2024-09-30", "2024-11-01", "A24"),
        _e(320, "2024-01-01", "2024-12-31", "2025-03-01", "A24b", "10-K", 2024, "FY"),
        _e(400, "2025-01-01", "2025-12-31", "2026-03-01", "A26", "10-K", 2025, "FY"),
    ])
    for r in Q.quarterly_series(cf):
        assert r["period_start"] <= r["period_end"], r


def test_orphan_stub_kept_unlabelled_not_dropped():
    cf = _cf([_e(10, "2020-03-27", "2020-03-31", "2020-06-01", "S1")])
    s = Q.quarterly_series(cf)
    assert len(s) == 1 and s[0]["fiscal_quarter"] is None
    assert s[0]["source"] == "reported_orphan"


def test_continuity_and_counts_use_dates_not_labels():
    cf = _cf([
        _e(0, "2019-01-01", "2019-03-31", "2019-05-01", "Z1"),
        _e(0, "2019-04-01", "2019-06-30", "2019-08-01", "Z2"),
        _e(0, "2019-07-01", "2019-09-30", "2019-11-01", "Z3"),
        _e(0, "2019-10-01", "2019-12-31", "2020-03-01", "Z4"),
        _e(50, "2020-01-01", "2020-03-31", "2020-05-01", "P1"),
        _e(60, "2020-04-01", "2020-06-30", "2020-08-01", "P2"),
    ])
    s = Q.quarterly_series(cf)
    status, start, seg = Q.continuity(s)
    assert status == "spac_successor" and start == "2020-01-01"
    rep, pos = Q.counts(s, seg, start)
    assert rep == 2 and pos == 2