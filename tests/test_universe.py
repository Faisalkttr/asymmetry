import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx import universe

TODAY = date(2026, 12, 10)

def test_stage_a_rejects_etf():
    sub = {"entityType": "etf", "exchanges": ["NYSE"], "filings": {"recent": {"forms": []}}}
    fl, warn, fatal = universe.stage_a(sub, "SPY", None, "SPDR S&P 500", TODAY)
    assert fatal is not None and fatal[1] == "ETF"

def test_stage_a_rejects_foreign_private_issuer():
    sub = {"entityType": "operating", "exchanges": ["NYSE"],
           "filings": {"recent": {"forms": [{"form": "20-F", "filingDate": "2025-03-15"}]}}}
    fl, warn, fatal = universe.stage_a(sub, "BHP", "1040", "BHP Group", TODAY)
    assert fatal is not None and fatal[1] == "FOREIGN_PRIVATE_ISSUER"

def test_stage_a_reads_REAL_sec_parallel_arrays():
    # SEC uses SINGULAR 'form' + parallel 'filingDate'. This is the regression guard.
    sub = {"entityType": "operating", "exchanges": ["Nasdaq"],
           "filings": {"recent": {
               "form": ["8-K", "10-K", "10-Q"],
               "filingDate": ["2026-11-20", "2026-02-12", "2025-11-10"]}}}
    fl, warn, fatal = universe.stage_a(sub, "AAL", "4512", "American Airlines", TODAY)
    tim = [f for f in fl if f["name"] == "filing_timeliness"][0]
    assert tim["value"] == "timely"
    assert tim["latest_10k_age_days"] < 500
    assert fatal is None or fatal[1] != "DELINQUENT_FILER"

def test_stage_a_flags_truly_delinquent():
    sub = {"entityType": "operating", "exchanges": ["Nasdaq"],
           "filings": {"recent": {"form": ["10-K"], "filingDate": ["2024-01-15"]}}}
    fl, warn, fatal = universe.stage_a(sub, "OLD", "3571", "Old Co", TODAY)
    assert fatal is not None and fatal[1] == "DELINQUENT_FILER"

def test_stage_b_counts_operating_quarters():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100e6, "start": "2024-01-01", "end": "2024-03-31", "fy": 2024, "fp": "Q1",
         "form": "10-Q", "accn": "001", "filed": "2024-05-10"},
        {"val": 220e6, "start": "2024-01-01", "end": "2024-06-30", "fy": 2024, "fp": "Q2",
         "form": "10-Q", "accn": "002", "filed": "2024-08-10"},
        {"val": 360e6, "start": "2024-01-01", "end": "2024-09-30", "fy": 2024, "fp": "Q3",
         "form": "10-Q", "accn": "003", "filed": "2024-11-10"}
    ]}}}}}
    fl, warn, fatal, meta = universe.stage_b(cf, TODAY)
    qf = [f for f in fl if f["name"] == "operating_quarters"][0]
    assert qf["value"] >= 3 and qf["positive_revenue_quarters"] >= 3

def test_stage_c_returns_indeterminate_on_empty_prices():
    fl, warn, fatal, meta = universe.stage_c(None, {"value": 1e9, "as_of": "2025-01-01",
                                                     "concept": "cover_page", "confidence": "high",
                                                     "class_coverage": "single"}, False)
    assert fatal is not None and fatal[0] == "INDETERMINATE"
    assert fatal[1] == "PRICE_DATA_UNAVAILABLE"
