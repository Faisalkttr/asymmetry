# asymx/scoring.py
from dataclasses import dataclass
from typing import Optional

WEIGHTS = {"structural_tailwind":10,"inflection_evidence":15,"business_quality":15,
           "balance_sheet_survival":10,"expectations_gap":15,"valuation":10,
           "optionality":10,"catalysts":5,"management_incentives":5,"evidence_quality":5}

def raw_score(factors: dict) -> float:
    assert set(factors) == set(WEIGHTS) and all(0 <= v <= 1 for v in factors.values())
    return sum(WEIGHTS[k]*v for k,v in factors.items())

@dataclass
class RiskFlags:
    going_concern: bool = False
    runway_months: Optional[float] = None     # unknown -> conservative cap
    serious_accounting_issue: bool = False
    single_unverified_customer: bool = False
    promotional_dilution: bool = False
    evidence_coverage: float = 0.0
    implausible_market_share: bool = False
    has_invalidation_condition: bool = True

def apply_caps(raw: float, f: RiskFlags):
    cap, reasons, override = 100.0, [], None
    if f.going_concern:              cap=min(cap,50); reasons.append("going_concern<=50")
    if f.runway_months is None or f.runway_months < 12:
                                     cap=min(cap,55); reasons.append("runway<12m_or_unknown<=55")
    if f.serious_accounting_issue:   cap=min(cap,50); reasons.append("accounting<=50")
    if f.single_unverified_customer: cap=min(cap,60); reasons.append("customer_concentration<=60")
    if f.promotional_dilution:       cap=min(cap,55); reasons.append("promo_dilution<=55")
    if f.implausible_market_share:   override="REJECT"; reasons.append("implausible_share")
    if not f.has_invalidation_condition: override="REJECT"; reasons.append("no_invalidation")
    if f.evidence_coverage < 0.70:   override="NO_RANK"; reasons.append("evidence<70%")
    return min(raw,cap), override, reasons

def score_band(s: float) -> str:
    if s < 60: return "REJECT"
    if s < 70: return "MONITOR"
    if s < 80: return "RESEARCH"
    if s < 90: return "PRIORITY_DEEP_DIVE"
    return "ADVERSARIAL_REVIEW"   # 90+ triggers extra adversarial pass, per spec