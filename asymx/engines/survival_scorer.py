"""Survival Risk Scorer — survival-v1.0
Implements the client-approved max-severity axis model.
Net debt is strictly excluded from the score (descriptive only).
"""

WEIGHTS = {"liquidity": 0.45, "leverage": 0.35, "dilution": 0.20}
SEVERITY_MAP = {"CLEARED": 0, "WATCH": 25, "TRIGGERED": 70, "SEVERE": 100}

def calculate_axis_severity(factors: list[dict]) -> dict:
    """Returns max severity, unknown count, and evidence coverage for an axis."""
    max_sev = 0
    unknowns = 0
    total = len(factors)
    verified = 0
    
    for f in factors:
        if f["status"] == "UNKNOWN":
            unknowns += 1
        else:
            verified += 1
            sev = SEVERITY_MAP.get(f.get("band", "NONE"), 0)
            if sev == 0 and f["status"] == "TRIGGERED": 
                sev = 70 # Fallback if band is missing but triggered
            max_sev = max(max_sev, sev)
            
    coverage = verified / total if total > 0 else 0
    return {"severity": max_sev, "unknowns": unknowns, "coverage": coverage}

def score_survival(runs: dict) -> dict:
    """
    runs: dict containing the State outputs from survival_rules.py
    """
    # 1. Group by Axis (Net Debt is intentionally excluded)
    liq_factors = [runs["runway_op"], runs["runway_fcf"], runs["financing"]]
    lev_factors = [runs["debt_12m"], runs["debt_24m"], runs["interest_cov"]]
    dil_factors = [runs["dilution"], runs["post_filing"]]
    
    liq = calculate_axis_severity(liq_factors)
    lev = calculate_axis_severity(lev_factors)
    dil = calculate_axis_severity(dil_factors)
    
    # 2. Calculate Verified Floor
    floor = (liq["severity"] * WEIGHTS["liquidity"] + 
             lev["severity"] * WEIGHTS["leverage"] + 
             dil["severity"] * WEIGHTS["dilution"])
             
    # 3. Calculate Uncertainty Bound (Penalty for UNKNOWNs)
    # Assume UNKNOWNs could be TRIGGERED (70) for the upper bound
    total_unknowns = liq["unknowns"] + lev["unknowns"] + dil["unknowns"]
    total_factors = 8 # 3 liq + 3 lev + 2 dil
    unknown_penalty = (total_unknowns / total_factors) * 70 
    upper_bound = min(100, floor + unknown_penalty)
    
    # 4. Verification Coverage
    total_verified = sum([liq["coverage"]*3, lev["coverage"]*3, dil["coverage"]*2]) / 8
    
    # 5. Classification
    classification = "VERIFIED" if total_unknowns == 0 else "PROVISIONAL"
    if floor >= 70: classification += "_HIGH_RISK"
    
    return {
        "verified_risk_floor": round(floor, 2),
        "uncertainty_upper_bound": round(upper_bound, 2),
        "verification_coverage": round(total_verified, 2),
        "classification": classification,
        "axes": {"liquidity": liq, "leverage": lev, "dilution": dil}
    }
