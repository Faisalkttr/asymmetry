"""
Tests for the AI Evidence Auditor.
Proves that the system will reject AI hallucinations and enforce the client's
mandate that deterministic facts cannot be overridden by narrative generation.
"""
import os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines.ai_auditor import EvidenceAuditor, VERDICT_VERIFIED, VERDICT_CONTRADICTED, VERDICT_MISSING

@pytest.fixture
def mock_factors():
    return {
        "operating_margin_trend": {"state": "AVAILABLE", "value": 150.0, "band": "IMPROVING"},
        "cfo_conversion": {"state": "AVAILABLE", "value": 1.2, "band": "STRONG"},
        "accruals": {"state": "UNKNOWN", "value": None, "band": "NONE"},
        "net_income": {"state": "AVAILABLE", "value": -5000000, "band": "NONE"} # Loss
    }

@pytest.fixture
def mock_texts():
    return {
        "0001234567-24-000001": {
            "mda": "management discussion analysis supply chain constraints impacted margins heavily this quarter but we expect recovery",
            "risks": "we face significant risks from foreign exchange rates and macroeconomic headwinds"
        }
    }

def test_approves_accurate_deterministic_claims(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            {"claim": "Operating margins are expanding and improving.", "source_type": "DETERMINISTIC_FACTOR", "reference": "operating_margin_trend"},
            {"claim": "Cash flow conversion is strong.", "source_type": "DETERMINISTIC_FACTOR", "reference": "cfo_conversion"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.is_approved is True
    assert res.verified == 2
    assert res.contradicted == 0

def test_rejects_hallucinated_trend(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            # AI claims deteriorating, but engine says IMPROVING
            {"claim": "Operating margins are deteriorating rapidly.", "source_type": "DETERMINISTIC_FACTOR", "reference": "operating_margin_trend"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.is_approved is False
    assert res.contradicted == 1
    assert res.claims[0].verdict == VERDICT_CONTRADICTED

def test_rejects_positive_claim_on_negative_value(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            # AI claims profit, but value is -5,000,000
            {"claim": "The company reported a strong net profit this year.", "source_type": "DETERMINISTIC_FACTOR", "reference": "net_income"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.is_approved is False
    assert res.contradicted == 1

def test_rejects_claim_on_unknown_factor(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            # Accruals is UNKNOWN, AI tries to claim it's strong
            {"claim": "Accruals quality is exceptionally strong.", "source_type": "DETERMINISTIC_FACTOR", "reference": "accruals"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.is_approved is False
    assert res.contradicted == 1

def test_validates_filing_text_citation(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            {"claim": "Management cited supply chain constraints in the MDA.", 
             "source_type": "FILING_TEXT", 
             "reference": "0001234567-24-000001|mda"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.is_approved is True
    assert res.verified == 1

def test_rejects_missing_text_accession(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    dossier = {
        "evidence_claims": [
            {"claim": "The CEO promised a dividend.", 
             "source_type": "FILING_TEXT", 
             "reference": "9999999999-99-999999|mda"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.missing == 1

def test_fails_if_verification_threshold_not_met(mock_factors, mock_texts):
    auditor = EvidenceAuditor(mock_factors, mock_texts)
    # 1 verified, 2 unsubstantiated (missing text) -> 33% verified. Fails the 50% gate.
    dossier = {
        "evidence_claims": [
            {"claim": "Cash flow conversion is strong.", "source_type": "DETERMINISTIC_FACTOR", "reference": "cfo_conversion"},
            {"claim": "CEO promised dividend.", "source_type": "FILING_TEXT", "reference": "bad_acc|mda"},
            {"claim": "Competitor went bankrupt.", "source_type": "FILING_TEXT", "reference": "bad_acc|risks"}
        ]
    }
    res = auditor.audit_dossier("TEST", dossier)
    assert res.verified == 1
    assert res.missing == 2
    assert res.is_approved is False
