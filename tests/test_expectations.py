from asymx.expectations import implied_growth, dcf_value, expectation_gap

def test_roundtrip():
    v = dcf_value(1000, 0.10, 0.15, 0.30)
    r = implied_growth(v, 1000, 0.15, 0.30)
    assert r["status"] == "OK" and abs(r["implied_growth_5y"] - 0.10) < 1e-4

def test_outside_bounds_not_clamped():
    r = implied_growth(10**9, 1000, 0.15, 0.30)
    assert r["status"] == "IMPLIED_GROWTH_OUTSIDE_SOLVER_BOUNDS"

def test_missing_capital_intensity_unknown():
    assert implied_growth(5000, 1000, 0.15, None)["status"] == "UNKNOWN"

def test_gap():
    assert({"status": "OK", "implied_growth_5y": 0.05}, 0.12)abs(expectation_gap({"status": "OK", "implied_growth_5y": 0.05}, 0.12)["gap_pp"] - 7.0) < 1e-9
