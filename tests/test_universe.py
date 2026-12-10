import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx import universe

def test_stage_a_rejects_etf():
    sub = {"entityType": "etf", "exchanges": ["NYSE"], "filings": {"recent": {"forms": []}}}
    fl, warn, fatal = universe.stage_a(sub, "SPY", None, "SPDR S&P 500", date.today())
    assert fatal is not None
    assert fatal[0] == "INELIGIBLE"
    assert fatal[1] == "ETF"

def test_stage_a_rejects_foreign_private_issuer():
    sub = {"entityType": "operating", "exchanges": ["NYSE"],
           "filings": {"recent": {"forms": [{"form": "20-F", "filingDate": "2025-03-15"}]}}}
    fl, warn, fatal = universe.stage_a(sub, "BHP", "1040", "BHP Group", date.today())
    assert fatal is not None
    assert fatal[1] == "FOREIGN_PRIVATE_ISSUER"

def test_stage_b_counts_operating_quarters():
    today = date.today()
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 100e6, "start": "2024-01-01", "end": f"2024-{i:02d}-30", "fy": 2024, "fp": f"Q{(i-1)//3+1}",
         "form": "10-Q", "accn": f"00{i}", "filed": f"2024-{i+2:02d}-10"}
        for i in [3, 6, 9]
    ]}}}}}
    fl, warn, fatal, meta = universe.stage_b(cf, today)
    qf = [f for f in fl if f["name"] == "operating_quarters"][0]
    assert qf["value"] >= 3
    assert qf["positive_revenue_quarters"] >= 3

def test_stage_c_returns_indeterminate_on_empty_prices():
    fl, warn, fatal, meta = universe.stage_c(None, {"value": 1e9, "as_of": "2025-01-01",
                                                     "concept": "cover_page", "confidence": "high",
                                                     "class_coverage": "single"}, False)
    assert fatal is not None
    assert fatal[0] == "INDETERMINATE"
    assert fatal[1] == "PRICE_DATA_UNAVAILABLE"
