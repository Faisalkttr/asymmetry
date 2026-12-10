import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx import universe

def test_stage_a_rejects_etf():
    sub = {"entityType": "etf", "exchanges": ["NYSE"], "filings": {"recent": {"forms": []}}}
    fl, warn, fatal = universe.stage_a(sub, "SPY", None, "SPDR S&P 500", date.today())
    assert fatal is not None and fatal[0] == "INELIGIBLE" and fatal[1] == "ETF"

def test_stage_a_rejects_foreign_private_issuer():
    sub = {"entityType": "operating", "exchanges": ["NYSE"],
           "filings": {"recent": {"forms": [{"form": "20-F", "filingDate": "2025-03-15"}]}}}
    fl, warn, fatal = universe.stage_a(sub, "BHP", "1040", "BHP Group", date.today())
    assert fatal is not None and fatal[1] == "FOREIGN_PRIVATE_ISSUER"

def test_stage_a_rejects_placeholder_ua_via_sec():
    from asymx.ingest.sec import SEC
    try:
        SEC("ASYM-X you@yourdomain.com"); assert False
    except ValueError:
        pass
    SEC("ASYM-X Research analyst@realfund.com")   # must not raise

def test_stage_b_counts_operating_quarters():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100e6, "start": "2024-01-01", "end": "2024-03-31", "fy": 2024, "fp": "Q1",
         "form": "10-Q", "accn": "001", "filed": "2024-05-10"},
        {"val": 220e6, "start": "2024-01-01", "end": "2024-06-30", "fy": 2024, "fp": "Q2",
         "form": "10-Q", "accn": "002", "filed": "2024-08-10"},
        {"val": 360e6, "start": "2024-01-01", "end": "2024-09-30", "fy": 2024, "fp": "Q3",
         "form": "10-Q", "accn": "003", "filed": "2024-11-10"}
    ]}}}}}
    fl, warn, fatal, meta = universe.stage_b(cf, date.today())
    qf = [f for f in fl if f["name"] == "operating_quarters"][0]
    assert qf["value"] >= 3
    assert qf["positive_revenue_quarters"] >= 3

def test_stage_c_returns_indeterminate_on_empty_prices():
    fl, warn, fatal, meta = universe.stage_c(None, {"value": 1e9, "as_of": "2025-01-01",
                                                     "concept": "cover_page", "confidence": "high",
                                                     "class_coverage": "single"}, False)
    assert fatal is not None and fatal[0] == "INDETERMINATE"
    assert fatal[1] == "PRICE_DATA_UNAVAILABLE"
