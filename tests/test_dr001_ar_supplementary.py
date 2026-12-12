import sys, os, inspect
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import scoring


def _is_ar(name):
    n = name.lower()
    return n == "ar" or n.startswith("ar_") or "asymmetry" in n


def test_ar_is_not_an_input_to_score_banding():
    assert not any(_is_ar(p) for p in inspect.signature(scoring.score_band).parameters)


def test_ar_is_not_an_input_to_cap_application():
    assert not any(_is_ar(p) for p in inspect.signature(scoring.apply_caps).parameters)


def test_risk_flags_carry_no_ar_field():
    assert not any(_is_ar(f) for f in scoring.RiskFlags.__dataclass_fields__)


def test_ar_cannot_be_smuggled_into_caps():
    factors = {k: 0.95 for k in scoring.WEIGHTS}
    raw = scoring.raw_score(factors)
    flags = scoring.RiskFlags(going_concern=True, runway_months=24, evidence_coverage=0.95)
    capped, override, reasons = scoring.apply_caps(raw, flags)
    assert capped == 50
    try:
        scoring.apply_caps(raw, flags, ar=6.5)
        raise AssertionError("apply_caps must not accept an AR argument")
    except TypeError:
        pass


def test_high_score_with_unknown_evidence_still_no_rank():
    factors = {k: 0.95 for k in scoring.WEIGHTS}
    raw = scoring.raw_score(factors)
    flags = scoring.RiskFlags(runway_months=24, evidence_coverage=0.65)
    capped, override, reasons = scoring.apply_caps(raw, flags)
    assert override == "NO_RANK"
