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
        _e(80, "2024-01-01", "2024-03-31", "2025-05-01", "A25"),
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A25"),
        _e(320, "2024-01-01", "2024-12-31", "2025-03-01", "A24", "10-K", 2024, "FY"),
        _e(400, "2025-01-01", "2025-12-31", "2026-03-01", "A26", "10-K", 2025, "FY"),
    ])
    by = {(r["fiscal_year"], r["fiscal_quarter"]): r
          for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by[(2025, "Q1")]["value"] == 100
    assert by[(2024, "Q1")]["value"] == 80


def test_derived_q4_stays_inside_its_own_fiscal_year():
    cf = _cf([
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A1"),
        _e(220, "2025-01-01", "2025-06-30", "2025-08-01", "A2"),
        _e(330, "2025-01-01", "2025-09-30", "2025-11-01", "A3"),
        _e(440, "2025-01-01", "2025-12-31", "2026-03-01", "A4", "10-K", 2025, "FY"),
    ])
    q4 = [r for r in Q.quarterly_series(cf)
          if (r["fiscal_year"], r["fiscal_quarter"]) == (2025, "Q4")][0]
    assert q4["value"] == 110
    assert q4["period_start"] == "2025-10-01" and q4["period_end"] == "2025-12-31"
    assert q4["source"] == "derived_Q4"


def test_in_progress_year_works_before_its_10k_exists():
    cf = _cf([
        _e(100, "2026-01-01", "2026-03-31", "2026-05-01", "B1"),
        _e(220, "2026-01-01", "2026-06-30", "2026-08-01", "B2"),
        _e(330, "2026-01-01", "2026-09-30", "2026-11-01", "B3"),
    ])
    by = {(r["fiscal_year"], r["fiscal_quarter"]): r
          for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by[(2026, "Q1")]["value"] == 100
    assert by[(2026, "Q2")]["value"] == 120
    assert by[(2026, "Q3")]["value"] == 110


def test_new_year_q1_is_written_from_its_own_10q():
    """Review #9: a Q1 10-Q has no YTD anchor; its quarter must still be labelled."""
    cf = _cf([
        _e(400, "2025-01-01", "2025-12-31", "2026-03-01", "A4", "10-K", 2025, "FY"),
        _e(110, "2026-01-01", "2026-03-31", "2026-05-01", "C1"),
    ])
    by = {(r["fiscal_year"], r["fiscal_quarter"]): r
          for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by[(2026, "Q1")]["value"] == 110
    assert by[(2026, "Q1")]["source"] == "reported"


def test_reported_standalone_quarter_preferred_over_derivation():
    cf = _cf([
        _e(100, "2025-01-01", "2025-03-31", "2025-05-01", "A1"),
        _e(120, "2025-04-01", "2025-06-30", "2025-08-01", "A2"),
        _e(220, "2025-01-01", "2025-06-30", "2025-08-01", "A2"),
        _e(340, "2025-01-01", "2025-09-30", "2025-11-01", "A3"),
    ])
    by = {(r["fiscal_year"], r["fiscal_quarter"]): r
          for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by[(2025, "Q2")]["value"] == 120
    assert by[(2025, "Q2")]["source"] == "reported"
    assert by[(2025, "Q3")]["value"] == 120 and by[(2025, "Q3")]["source"] == "derived_Q3"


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


def test_sub_quarter_stub_is_excluded_from_quarterly_series():
    cf = _cf([_e(10, "2020-03-27", "2020-03-31", "2020-06-01", "S1")])
    assert Q.quarterly_series(cf) == []


def test_lone_fiscal_start_quarter_is_labelled_q1():
    cf = _cf([_e(50, "2020-01-01", "2020-03-31", "2020-05-01", "P1")])
    s = Q.quarterly_series(cf)
    assert len(s) == 1
    assert s[0]["fiscal_quarter"] == "Q1" and s[0]["fiscal_year"] == 2020


def test_lone_mid_year_quarter_stays_orphan():
    cf = _cf([_e(50, "2019-04-01", "2019-06-30", "2019-08-01", "Z2")])
    s = Q.quarterly_series(cf)
    assert len(s) == 1
    assert s[0]["fiscal_quarter"] is None
    assert s[0]["source"] == "reported_orphan"


def test_lone_quarter_mix_labels_only_fiscal_start_months():
    cf = _cf([
        _e(0, "2019-01-01", "2019-03-31", "2019-05-01", "Z1"),
        _e(0, "2019-04-01", "2019-06-30", "2019-08-01", "Z2"),
        _e(50, "2020-01-01", "2020-03-31", "2020-05-01", "P1"),
    ])
    by = {r["period_start"]: r for r in Q.quarterly_series(cf)}
    assert len(by) == 3
    assert by["2019-01-01"]["fiscal_quarter"] == "Q1"
    assert by["2019-04-01"]["fiscal_quarter"] == "Q2"   # chains from the Jan-anchored Q1
    assert by["2020-01-01"]["fiscal_quarter"] == "Q1"


def test_lone_q1_of_non_calendar_fy_uses_inferred_fy_start_month():
    cf = _cf([
        _e(300, "2018-07-01", "2019-06-30", "2019-09-01", "A1", "10-K", 2019, "FY"),
        _e(320, "2019-07-01", "2020-06-30", "2020-09-01", "A2", "10-K", 2020, "FY"),
        _e(90, "2020-07-01", "2020-09-30", "2020-11-01", "Q1n"),
    ])
    q = [r for r in Q.quarterly_series(cf) if r["period_start"] == "2020-07-01"][0]
    assert q["fiscal_quarter"] == "Q1"
    assert q["fiscal_year"] == 2021        # FY ending June 2021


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


def test_chaining_reported_quarters_labelled_without_ytd_anchor():
    cf = _cf([
        _e(100, "2026-01-01", "2026-03-31", "2026-05-01", "C1"),
        _e(110, "2026-04-01", "2026-06-30", "2026-08-01", "C2"),
        _e(120, "2026-07-01", "2026-09-30", "2026-11-01", "C3"),
    ])
    by = {r["fiscal_quarter"]: r for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by["Q2"]["value"] == 110 and by["Q2"]["source"] == "reported"
    assert by["Q3"]["value"] == 120 and by["Q3"]["source"] == "reported"


def test_q4_derived_from_annual_minus_three_quarters_when_no_ninemonth():
    cf = _cf([
        _e(100, "2026-01-01", "2026-03-31", "2026-05-01", "D1"),
        _e(110, "2026-04-01", "2026-06-30", "2026-08-01", "D2"),
        _e(120, "2026-07-01", "2026-09-30", "2026-11-01", "D3"),
        _e(460, "2026-01-01", "2026-12-31", "2027-03-01", "D4", "10-K", 2026, "FY"),
    ])
    q4 = [r for r in Q.quarterly_series(cf)
          if (r["fiscal_year"], r["fiscal_quarter"]) == (2026, "Q4")][0]
    assert q4["value"] == 130
    assert q4["period_start"] == "2026-10-01" and q4["period_end"] == "2026-12-31"


def test_twenty_nine_week_half_is_recognised():
    """17+12 weeks = 203 days; previously dropped, losing Q2 and Q3."""
    assert Q._cls(203) == "half"
    cf = _cf([
        _e(170, "2026-01-04", "2026-05-02", "2026-06-01", "E1"),   # 17 weeks
        _e(290, "2026-01-04", "2026-07-25", "2026-09-01", "E2"),   # 203-day half
        _e(410, "2026-01-04", "2026-10-17", "2026-12-01", "E3"),   # 287-day 9M
    ])
    by = {r["fiscal_quarter"]: r for r in Q.quarterly_series(cf) if r["fiscal_quarter"]}
    assert by["Q2"]["value"] == 120
    assert by["Q3"]["value"] == 120
