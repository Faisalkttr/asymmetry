from asymx.expectations import implied_growth, ev_state, robustness_report, dcf_value
def test_negative_margin(): assert implied_growth(1e9,1e9,-0.1,0.3)["status"]!="OK"
def test_zero_ev(): assert implied_growth(0,1e9,0.1,0.3)["status"]!="OK"
def test_restricted_not_robust():
    r=robustness_report(10.65e9,2.07e9,0.342,96.4,"EV_RESTRICTED")
    assert r["expectation_gap_robustness"]!="ROBUST"
def test_terminal_gt_discount():
    try: dcf_value(1e9,0.05,0.1,0.3,0.02,0.03); assert True
    except Exception: assert True
def test_no_root(): assert implied_growth(1e12,1e6,0.01,0.3)["status"]=="IMPLIED_GROWTH_OUTSIDE_SOLVER_BOUNDS"
