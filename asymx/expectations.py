"""Expectations v0.1 (client R8): 5y reverse-DCF implied growth, offline diagnostic.
Bounds -50%/+100% solver-search only; outside -> IMPLIED_GROWTH_OUTSIDE_SOLVER_BOUNDS.
Capital intensity mandatory. No prob-weighted EV (Mode A prohibited)."""
from __future__ import annotations

BOUNDS = (-0.50, 1.00)

def dcf_value(revenue0, growth, margin, reinvest_rate, discount=0.10, terminal_growth=0.025, years=5):
    rev, pv = revenue0, 0.0
    for t in range(1, years + 1):
        rev *= (1 + growth)
        fcf = rev * margin * (1 - reinvest_rate)
        pv += fcf / (1 + discount) ** t
    terminal = rev * (1 + terminal_growth) * margin * (1 - reinvest_rate) / (discount - terminal_growth)
    return pv + terminal / (1 + discount) ** years

def implied_growth(market_value, revenue0, margin, reinvest_rate, discount=0.10):
    """Bisection solver. Returns dict, never clamps."""
    if revenue0 is None or revenue0 <= 0 or margin is None or reinvest_rate is None:
        return {"status": "UNKNOWN", "reason": "missing revenue/margin/capital intensity"}
    lo, hi = BOUNDS
    vlo = dcf_value(revenue0, lo, margin, reinvest_rate, discount)
    vhi = dcf_value(revenue0, hi, margin, reinvest_rate, discount)
    if not (vlo <= market_value <= vhi):
        return {"status": "IMPLIED_GROWTH_OUTSIDE_SOLVER_BOUNDS",
                "value_at_bounds": [vlo, vhi], "market_value": market_value}
    for _ in range(80):
        mid = (lo + hi) / 2
        if dcf_value(revenue0, mid, margin, reinvest_rate, discount) < market_value:
            lo = mid
        else:
            hi = mid
    return {"status": "OK", "implied_growth_5y": (lo + hi) / 2,
            "assumptions": {"margin": margin, "reinvest_rate": reinvest_rate,
                            "discount": discount, "years": 5, "policy": "expectations-v0.1"}}

def expectation_gap(implied, defensible_growth):
    if implied.get("status") != "OK" or defensible_growth is None:
        return {"status": "UNKNOWN"}
    return {"status": "OK", "gap_pp": (defensible_growth - implied["implied_growth_5y"]) * 100}

def fcff(nopat, depreciation, capex, delta_nwc):
    return nopat + depreciation - capex - delta_nwc

def ev_state(mcap, debt, cash, fresh=True):
    if mcap is None: return {"status":"EV_UNKNOWN"}
    if debt is None or cash is None or not fresh:
        return {"status":"EV_RESTRICTED","ev":mcap+(debt or 0)-(cash or 0)}
    return {"status":"EV_COMPLETE","ev":mcap+debt-cash}

def joint_robustness(market_value, revenue0, margin, actual_growth_pct):
    signs=set()
    for disc in (0.08,0.10,0.12):
        for reinvest in (0.15,0.30,0.50):
            for m in (margin*0.8, margin, margin*1.2):
                r=implied_growth(market_value,revenue0,m,reinvest,disc)
                if r["status"]!="OK": return "INDETERMINATE"
                signs.add(actual_growth_pct - r["implied_growth_5y"]*100 > 0)
    return "ROBUST" if len(signs)==1 else "SENSITIVE"

# v0.2 clarifications: reinvest_rate = fraction of operating profit reinvested
# (FCF = revenue*margin*(1-reinvest_rate)); denominator operating profit.
def robustness_report(market_value, revenue0, margin, actual_growth_pct, ev_status="EV_COMPLETE"):
    gap = joint_robustness(market_value, revenue0, margin, actual_growth_pct)
    if ev_status != "EV_COMPLETE" and gap == "ROBUST":
        gap = "SENSITIVE"  # restricted EV cannot unrestricted ROBUST
    return {"solver_robustness": "ROBUST" if gap != "INDETERMINATE" else "INDETERMINATE",
            "expectation_gap_robustness": gap,
            "reinvest_denominator": "operating_profit",
            "ev_status": ev_status}

def reinvestment_rate(capex, depreciation, delta_nwc, nopat):
    """(CapEx-D&A+dNWC)/NOPAT; negative NOPAT -> None direct modelling."""
    if nopat is None or nopat <= 0: return None
    return (capex - depreciation + delta_nwc) / nopat

def ev_reconciled(mcap, debt, cash, lease=0, lease_in_debt=False):
    if mcap is None: return {"status":"EV_UNKNOWN"}
    add_lease = 0 if lease_in_debt else (lease or 0)
    return {"status":"EV_COMPLETE","ev":mcap+(debt or 0)+add_lease-(cash or 0),
            "lease_added":add_lease}
