from asymx.asymmetry import Scenario, ScenarioSet, expected_value, asymmetry_ratio
from asymx.scoring import RiskFlags, apply_caps, raw_score, WEIGHTS
from asymx.valuation import implied_growth, dcf_equity
from asymx.calibration import brier

def test_client_example():
    ss = ScenarioSet(Scenario("bear", .25, -.60, .60), Scenario("base", .45, .40),
                     Scenario("bull", .25, 2.50), Scenario("outlier", .05, 7.00))
    assert abs(expected_value(ss) - 1.005) < 1e-9
    assert abs(asymmetry_ratio(ss) - 6.5) < 1e-9

def test_caps():
    raw = raw_score({k: 0.9 for k in WEIGHTS})
    capped, override, _ = apply_caps(raw, RiskFlags(going_concern=True, runway_months=8, evidence_coverage=0.85))
    assert capped == 50 and override is None
    _, override2, _ = apply_caps(raw, RiskFlags(runway_months=24, evidence_coverage=0.65))
    assert override2 == "NO_RANK"

def test_reverse_dcf():
    g = implied_growth(2e9, 100e6, 0.20, 0.5)
    assert abs(dcf_equity(100e6, g, 0.20, 0.5) - 2e9) < 1e4

def test_brier():
    assert abs(brier([.2]*5, [1, 0, 0, 0, 0]) - 0.16) < 1e-12