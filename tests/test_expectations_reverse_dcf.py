"""Reverse-DCF fixture tests. No network, no database, no company data.
Every input here is invented; nothing in this file may be quoted as a result.
"""
import json, os, sys
from decimal import Decimal
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import expectations as E

D = Decimal


def base(**over):
    kw = dict(enterprise_value=None, current_revenue=D(1000),
              current_operating_margin=D("0.10"), tax_rate=D("0.25"),
              wacc=D("0.10"), terminal_growth=D("0.025"),
              capital_intensity=D("0.30"), projection_years=5)
    kw.update(over)
    return E.ReverseDCFInputs(**kw)


def perpetuity():
    """g=0, g_term=0, ci=0, tax=0: two-stage collapses to NOPAT/wacc."""
    return base(enterprise_value=D(100), current_revenue=D(100),
                current_operating_margin=D("0.10"), tax_rate=D(0),
                wacc=D("0.10"), terminal_growth=D(0), capital_intensity=D(0))


def solve(i):
    return E.reverse_dcf(i)


def test_perpetuity_anchor_exact():
    r = solve(perpetuity())
    assert r["status"] == E.SOLVED
    assert abs(r["implied_growth"]) < D("1e-9")


def test_round_trip_recovers_input_growth():
    for g in ("0.03", "0.08", "0.15"):
        ev = E.forward_ev(base(), D(g))
        r = solve(base(enterprise_value=ev))
        assert r["status"] == E.SOLVED
        assert abs(r["implied_growth"] - D(g)) < D("1e-9")
        assert abs(D(r["evidence"]["residual"])) <= max(D("1"), ev * D("1e-9"))


def test_forward_ev_monotonic_increasing_for_base_fixture():
    vals = [E.forward_ev(base(), D(g)) for g in ("-0.20", "0", "0.05", "0.10", "0.30")]
    assert all(a < b for a, b in zip(vals, vals[1:]))


def test_higher_ev_implies_higher_implied_growth():
    ev = E.forward_ev(base(), D("0.08"))
    g_lo = solve(base(enterprise_value=ev))["implied_growth"]
    g_hi = solve(base(enterprise_value=ev * D("1.2")))["implied_growth"]
    assert g_hi > g_lo


def test_higher_margin_implies_lower_implied_growth():
    ev = E.forward_ev(base(), D("0.08"))
    g = solve(base(enterprise_value=ev,
                   current_operating_margin=D("0.15")))["implied_growth"]
    assert g < D("0.08")


def test_no_solution_outside_bounds_returns_none_not_a_clipped_number():
    ev = E.forward_ev(base(), D("1.00")) * 2
    r = solve(base(enterprise_value=ev))
    assert r["status"] == E.NO_SOLUTION
    assert r["implied_growth"] is None
    assert "ev_at_low_growth" in r["evidence"] and "ev_at_high_growth" in r["evidence"]


@pytest.mark.parametrize("over,fragment", [
    (dict(wacc=D("0.02"), terminal_growth=D("0.03")), "wacc must exceed terminal_growth"),
    (dict(current_revenue=None), "missing required input"),
    (dict(capital_intensity=None), "missing required input"),
    (dict(enterprise_value=D(-5)), "enterprise_value must be positive"),
    (dict(tax_rate=D("1.5")), "tax_rate outside"),
    (dict(projection_years=0), "projection_years"),
])
def test_invalid_inputs_never_zeroed(over, fragment):
    kw = dict(enterprise_value=D(500))
    kw.update(over)                      # over wins; no duplicate keyword
    r = solve(base(**kw))
    assert r["status"] == E.INVALID
    assert r["implied_growth"] is None
    assert fragment in r["evidence"]["reason"]


def test_reinvestment_heavy_but_value_creating_still_round_trips():
    # ci=0.90 with margin 0.10: incremental ROIC 11.1% > 10% WACC, so growth is
    # value-CREATING and EV rises with g (837.86 at g=-0.5 vs 6517.85 at g=1.0).
    # The earlier draft mislabelled this configuration as value-destroying.
    i = base(enterprise_value=None, current_operating_margin=D("0.10"),
             tax_rate=D(0), capital_intensity=D("0.90"))
    ev = E.forward_ev(i, D("0.05"))
    r = solve(base(enterprise_value=ev, current_operating_margin=D("0.10"),
                   tax_rate=D(0), capital_intensity=D("0.90")))
    assert r["status"] == E.SOLVED
    assert abs(r["implied_growth"] - D("0.05")) < D("1e-9")


def test_value_destroying_intensity_recovers_or_reports_multiplicity():
    # ci=1.50: incremental ROIC 6.7% < 10% WACC. The terminal base can still
    # dominate, so EV(g) may be non-monotonic and admit several roots. The
    # solver must either recover the true root or list all of them; it must
    # never return a single silently-chosen root of several.
    i = base(enterprise_value=None, current_operating_margin=D("0.10"),
             tax_rate=D(0), capital_intensity=D("1.50"))
    ev = E.forward_ev(i, D("0.05"))
    r = solve(base(enterprise_value=ev, current_operating_margin=D("0.10"),
                   tax_rate=D(0), capital_intensity=D("1.50")))
    if r["status"] == E.SOLVED:
        assert abs(r["implied_growth"] - D("0.05")) < D("1e-6")
    else:
        assert r["status"] == E.MULTIPLE
        assert r["implied_growth"] is None
        roots = [D(x) for x in r["evidence"]["roots"]]
        assert any(abs(g - D("0.05")) < D("1e-6") for g in roots)


def test_decimal_purity_and_no_probability_or_score_keys():
    r = solve(base(enterprise_value=D(900)))
    assert isinstance(r["implied_growth"], Decimal)

    def walk(x):
        if isinstance(x, float):
            raise AssertionError("float leaked into result")
        if isinstance(x, dict):
            for k, v in x.items():
                assert k not in ("probability", "expected_return", "score", "confidence")
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(r)


def test_determinism_identical_serialisation():
    a = json.dumps(solve(base(enterprise_value=D(900))), sort_keys=True, default=str)
    b = json.dumps(solve(base(enterprise_value=D(900))), sort_keys=True, default=str)
    assert a == b
