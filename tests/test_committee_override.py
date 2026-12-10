import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import scoring

def test_committee_cannot_override_going_concern():
    factors = {k: 0.95 for k in scoring.WEIGHTS}
    raw = scoring.raw_score(factors)
    flags = scoring.RiskFlags(going_concern=True, runway_months=24, evidence_coverage=0.95)
    capped, override, reasons = scoring.apply_caps(raw, flags)
    assert capped == 50
    assert override is None
    assert "going_concern<=50" in reasons

def test_evidence_below_70_forces_no_rank():
    factors = {k: 0.95 for k in scoring.WEIGHTS}
    raw = scoring.raw_score(factors)
    flags = scoring.RiskFlags(runway_months=24, evidence_coverage=0.65)
    capped, override, reasons = scoring.apply_caps(raw, flags)
    assert override == "NO_RANK"
    assert "evidence<70%" in reasons
