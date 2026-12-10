import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import quarterly

def test_single_quarter_reported():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100e6, "start": "2025-01-01", "end": "2025-03-31", "fy": 2025, "fp": "Q1",
         "form": "10-Q", "accn": "001", "filed": "2025-05-10"}
    ]}}}}}
    series = quarterly.quarterly_series(cf)
    assert (2025, 1) in series
    assert series[(2025, 1)]["derivation_type"] == "reported_quarter"
    assert series[(2025, 1)]["revenue_value"] == 100e6

def test_derived_q2_from_ytd():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100e6, "start": "2025-01-01", "end": "2025-03-31", "fy": 2025, "fp": "Q1",
         "form": "10-Q", "accn": "001", "filed": "2025-05-10"},
        {"val": 220e6, "start": "2025-01-01", "end": "2025-06-30", "fy": 2025, "fp": "Q2",
         "form": "10-Q", "accn": "002", "filed": "2025-08-10"}
    ]}}}}}
    series = quarterly.quarterly_series(cf)
    assert (2025, 2) in series
    assert series[(2025, 2)]["derivation_type"] == "derived_from_ytd"
    assert series[(2025, 2)]["revenue_value"] == 120e6

def test_vertiv_shell_prefix():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 0, "start": "2016-01-01", "end": "2016-03-31", "fy": 2016, "fp": "Q1",
         "form": "10-Q", "accn": "001", "filed": "2016-05-10"},
        {"val": 0, "start": "2016-04-01", "end": "2016-06-30", "fy": 2016, "fp": "Q2",
         "form": "10-Q", "accn": "002", "filed": "2016-08-10"},
        {"val": 0, "start": "2016-07-01", "end": "2016-09-30", "fy": 2016, "fp": "Q3",
         "form": "10-Q", "accn": "003", "filed": "2016-11-10"},
        {"val": 0, "start": "2016-10-01", "end": "2016-12-31", "fy": 2016, "fp": "FY",
         "form": "10-K", "accn": "004", "filed": "2017-03-10"},
        {"val": 500e6, "start": "2020-01-01", "end": "2020-03-31", "fy": 2020, "fp": "Q1",
         "form": "10-Q", "accn": "005", "filed": "2020-05-10"},
        {"val": 520e6, "start": "2020-04-01", "end": "2020-06-30", "fy": 2020, "fp": "Q2",
         "form": "10-Q", "accn": "006", "filed": "2020-08-10"}
    ]}}}}}
    series = quarterly.quarterly_series(cf)
    status, start, seg = quarterly.continuity(series)
    assert status == "spac_successor"
    assert start == (2020, 1)
    reported, positive = quarterly.counts(series, seg, start)
    assert reported == 2
    assert positive == 2
