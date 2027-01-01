"""Evidence Auditor ai-v1.1: rank gate, positive-match verification, single tally.
No network, no database. Factor and text fixtures are synthetic."""
import os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines.ai_auditor import (EvidenceAuditor, VERIFIED, CONTRADICTED,
                                       UNSUBSTANTIATED, MISSING, PERIOD_MISMATCH,
                                       RANK_ELIGIBLE, NO_RANK)

FACTORS = {
    "operating_margin_trend": {"state": "AVAILABLE", "value": 150.0, "band": "IMPROVING"},
    "cfo_conversion": {"state": "AVAILABLE", "value": 1.2, "band": "STRONG"},
    "accruals": {"state": "UNKNOWN", "value": None, "band": "NONE"},
    "net_income": {"state": "AVAILABLE", "value": -5_000_000, "band": "NONE"},
}
TEXTS = {"ACC-1": {"mda": "management discussion supply chain constraints impacted "
                          "margins heavily this quarter but we expect recovery",
                   "period_end": "2026-09-30",
                   "risks": "foreign exchange rates and macroeconomic headwinds"}}


def aud(claims):
    return EvidenceAuditor(FACTORS, TEXTS).audit_dossier("T", {"evidence_claims": claims})


def C(claim, st, ref, **kw):
    return dict(claim=claim, source_type=st, reference=ref, **kw)


def test_band_match_verifies_and_contradiction_blocks():
    r = aud([C("Operating margins are expanding.", "DETERMINISTIC_FACTOR",
               "operating_margin_trend"),
             C("Cash flow conversion is weak.", "DETERMINISTIC_FACTOR", "cfo_conversion")])
    assert r.claims[0].verdict == VERIFIED
    assert r.claims[1].verdict == CONTRADICTED
    assert r.rank() == NO_RANK


def test_positive_claim_on_unknown_state_contradicted():
    r = aud([C("Accruals quality is exceptionally strong.", "DETERMINISTIC_FACTOR", "accruals")])
    assert r.claims[0].verdict == CONTRADICTED and r.rank() == NO_RANK


def test_sign_contradiction():
    r = aud([C("The company reported a strong net profit.", "DETERMINISTIC_FACTOR", "net_income")])
    assert r.claims[0].verdict == CONTRADICTED


def test_unmatched_factor_claim_is_unsubstantiated_not_verified():
    r = aud([C("Working capital discipline improved markedly.", "DETERMINISTIC_FACTOR",
               "cfo_conversion")])
    assert r.claims[0].verdict == UNSUBSTANTIATED


def test_unknown_source_type_counted_once():
    r = aud([C("x", "SOMETHING_ELSE", "y")])
    assert r.missing == 1 and r.total == 1 and r.contradicted == 0


def test_period_context_mismatch():
    r = aud([C("Quarterly revenue growth was driven by new contracts.",
               "FILING_TEXT", "ACC-1|mda", period_end="2026-06-30")])
    assert r.claims[0].verdict == PERIOD_MISMATCH


def test_material_filing_claim_with_good_overlap_stays_unsubstantiated():
    r = aud([C("Management cited supply chain constraints in the MDA.",
               "FILING_TEXT", "ACC-1|mda", period_end="2026-09-30")])
    assert r.claims[0].verdict == UNSUBSTANTIATED
    assert r.rank() == NO_RANK


def test_immaterial_filing_claim_can_verify_on_overlap():
    r = aud([C("Management cited supply chain constraints in the MDA.",
               "FILING_TEXT", "ACC-1|mda", period_end="2026-09-30", material=False)])
    assert r.claims[0].verdict == VERIFIED


def test_fifty_percent_verified_is_no_rank():
    claims = [C("Operating margins are expanding.", "DETERMINISTIC_FACTOR",
                "operating_margin_trend"),
              C("Management cited supply chain constraints in the MDA.",
                "FILING_TEXT", "ACC-1|mda", period_end="2026-09-30")]
    r = aud(claims)
    assert r.verified == 1 and r.total == 2 and r.verified_share == 0.5
    assert r.rank() == NO_RANK


def test_seventy_percent_with_all_material_supported_is_rank_eligible():
    claims = [C("Operating margins are expanding.", "DETERMINISTIC_FACTOR",
                "operating_margin_trend"),
              C("Cash flow conversion is strong.", "DETERMINISTIC_FACTOR", "cfo_conversion"),
              C("Net income is negative.", "DETERMINISTIC_FACTOR", "net_income"),
              C("Management cited supply chain constraints in the MDA.",
                "FILING_TEXT", "ACC-1|mda", period_end="2026-09-30", material=False)]
    r = aud(claims)
    assert r.verified == 4 and r.verified_share == 1.0
    assert r.rank() == RANK_ELIGIBLE


def test_missing_accession_is_missing():
    r = aud([C("The CEO promised a dividend.", "FILING_TEXT", "NOPE|mda")])
    assert r.claims[0].verdict == MISSING


def test_policy_version_and_overlap_status_in_manifest():
    r = aud([C("Operating margins are expanding.", "DETERMINISTIC_FACTOR",
               "operating_margin_trend")])
    d = r.to_dict()
    assert d["policy_version"] == "ai-v1.1"
    assert d["overlap_threshold_status"] == "PROVISIONAL_UNVALIDATED"
    assert d["rank"] == NO_RANK or d["rank"] == RANK_ELIGIBLE
