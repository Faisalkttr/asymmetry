import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx import universe

TODAY = date(2026, 12, 11)


def test_permanent_stage_b_not_masked_by_transient_stage_c():
    a = ([], [], None)
    b = ([], [], ("INELIGIBLE", "INSUFFICIENT_QUARTER_HISTORY", "fundamentals"), {})
    c = ([], [], ("INDETERMINATE", "PRICE_DATA_UNAVAILABLE", "market_data"), {})
    res = universe.assemble("123", TODAY, a, b, c)
    assert res.status == "INELIGIBLE"
    assert res.reason_code == "INSUFFICIENT_QUARTER_HISTORY"
    assert res.stage == "fundamentals"
    assert res.retryable is False


def test_stage_a_outranks_everything():
    a = ([], [], ("INELIGIBLE", "FOREIGN_PRIVATE_ISSUER", "security_type"))
    b = ([], [], ("INELIGIBLE", "INSUFFICIENT_QUARTER_HISTORY", "fundamentals"), {})
    c = ([], [], ("INDETERMINATE", "PRICE_DATA_UNAVAILABLE", "market_data"), {})
    res = universe.assemble("123", TODAY, a, b, c)
    assert res.reason_code == "FOREIGN_PRIVATE_ISSUER"
    assert res.stage == "security_type"


def test_transient_c_still_indeterminate_when_a_and_b_pass():
    a = ([], [], None)
    b = ([], [], None, {})
    c = ([], [], ("INDETERMINATE", "PRICE_DATA_UNAVAILABLE", "market_data"), {})
    res = universe.assemble("123", TODAY, a, b, c)
    assert res.status == "INDETERMINATE" and res.retryable is True


def test_funnel_metrics_separate_stage_c_from_overall():
    rows = [
        ("INELIGIBLE", "security_type", "ETF", 10),
        ("INELIGIBLE", "fundamentals", "INSUFFICIENT_QUARTER_HISTORY", 5),
        ("INDETERMINATE", "market_data", "PRICE_DATA_UNAVAILABLE", 30),
        ("INELIGIBLE", "market_data", "ILLIQUID", 20),
        ("QUALIFIED", "", "", 35),
    ]
    m = universe.summarize_decisions(rows)
    assert m["total_logged"] == 100
    assert m["funnel"]["exited_a"] == 10
    assert m["funnel"]["exited_b"] == 5
    assert m["funnel"]["entered_c"] == 85
    assert m["stage_c"]["symbols_resolved"] == 55
    assert m["stage_c"]["resolution_rate"] == round(55 / 85, 3)
    assert m["overall_determinacy"] == 0.7
    assert m["short_history_new_listings"] == 5


def test_retention_demotions_excluded_from_candidate_funnel():
    rows = [("QUALIFIED", "", "", 10),
            ("INELIGIBLE", "retention", "FELL_BELOW_RETENTION_FLOOR", 4)]
    m = universe.summarize_decisions(rows)
    assert m["total_logged"] == 14
    assert m["funnel"]["entered_a"] == 10
    assert m["funnel"]["retention_demotions"] == 4


def test_tiingo_rows_normalized_to_twelvedata_shape():
    raw = [{"date": "2026-12-01T00:00:00+00:00", "close": 10.0, "volume": 100,
            "adjClose": 9.0},
           {"date": "2026-12-03T00:00:00+00:00", "close": 12.0, "volume": 200,
            "adjClose": 11.0}]
    out = universe._normalize_tiingo(raw)
    assert out[0]["datetime"] == "2026-12-03"      # descending, like Twelve Data
    assert out[0]["close"] == 12.0                 # RAW close, not adjClose
    assert "datetime" in out[1] and out[1]["volume"] == 100


def test_non_usd_currency_quarantined():
    rows = [{"datetime": date.today().isoformat(), "close": 10.0, "volume": 1e6}]
    shares = {"value": 1e8, "as_of": "2026-11-01", "concept": "cover_page",
              "confidence": "high", "class_coverage": "single"}
    fl, warn, fatal, meta = universe.stage_c(rows, shares, False,
                                             {"currency": "CAD", "exchange": "TSX"})
    assert fatal[0] == "QUARANTINED" and fatal[1] == "NON_USD_CURRENCY"
