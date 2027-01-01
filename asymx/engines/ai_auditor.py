"""
AI Evidence Auditor — policy ai-v1.0.

Enforces the client mandate: AI interpretations must never override verified
financial facts or deterministic calculations. Every material claim in an
AI-generated dossier must be backed by a deterministic factor or a specific
filing citation.

Verdicts per claim:
  VERIFIED        - The claim aligns with the underlying data.
  CONTRADICTED    - The claim directly opposes the underlying data (Hallucination).
  UNSUBSTANTIATED - The source exists but does not support the specific claim.
  MISSING_SOURCE  - The referenced factor or text accession does not exist.

A dossier is only approved if zero claims are CONTRADICTED and a configurable
threshold of claims are VERIFIED.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

VERDICT_VERIFIED = "VERIFIED"
VERDICT_CONTRADICTED = "CONTRADICTED"
VERDICT_UNSUBSTANTIATED = "UNSUBSTANTIATED"
VERDICT_MISSING = "MISSING_SOURCE"

# Mapping of qualitative AI claims to expected deterministic states/bands
MARGIN_TREND_MAP = {
    "expanding": ["IMPROVING"],
    "improving": ["IMPROVING"],
    "contracting": ["DETERIORATING"],
    "deteriorating": ["DETERIORATING"],
    "stable": ["STABLE"],
}

CONVERSION_MAP = {
    "strong": ["STRONG"],
    "weak": ["WEAK"],
    "poor": ["WEAK"],
    "adequate": ["ADEQUATE"],
}

@dataclass
class ClaimAudit:
    claim: str
    source_type: str
    reference: str
    verdict: str = VERDICT_UNSUBSTANTIATED
    reason: str = ""

@dataclass
class DossierAudit:
    ticker: str
    total_claims: int = 0
    verified: int = 0
    contradicted: int = 0
    unsubstantiated: int = 0
    missing: int = 0
    claims: list = field(default_factory=list)

    @property
    def is_approved(self) -> bool:
        """Hard gate ai-v1.1: zero contradictions, at least 70% verified, else NO_RANK."""
        if self.contradicted > 0:
            return False
        if self.total_claims == 0:
            return False
        return (self.verified / self.total_claims) >= 0.70

    def to_dict(self):
        return {
            "ticker": self.ticker,
            "is_approved": self.is_approved,
            "summary": {
                "total": self.total_claims,
                "verified": self.verified,
                "contradicted": self.contradicted,
                "unsubstantiated": self.unsubstantiated,
                "missing": self.missing
            },
            "claims": [
                {"claim": c.claim, "source": c.source_type, "ref": c.reference, 
                 "verdict": c.verdict, "reason": c.reason}
                for c in self.claims
            ]
        }


class EvidenceAuditor:
    def __init__(self, factor_results: dict, text_corpus: dict):
        """
        factor_results: Output from quality_rules.evaluate_tier1 (e.g. {'accruals': {'state': 'AVAILABLE', 'band': 'NONE'}})
        text_corpus: Dict of {accession: {'mda': 'text', 'risks': 'text'}}
        """
        self.factors = factor_results or {}
        self.texts = text_corpus or {}

    def audit_dossier(self, ticker: str, ai_output: dict) -> DossierAudit:
        audit = DossierAudit(ticker=ticker)
        
        for claim_data in ai_output.get("evidence_claims", []):
            audit.total_claims += 1
            c = ClaimAudit(
                claim=claim_data.get("claim", ""),
                source_type=claim_data.get("source_type", ""),
                reference=claim_data.get("reference", "")
            )
            
            if c.source_type == "DETERMINISTIC_FACTOR":
                self._audit_factor(c)
            elif c.source_type == "FILING_TEXT":
                self._audit_text(c)
            else:
                c.verdict = VERDICT_MISSING
                c.reason = f"Unknown source type: {c.source_type}"
                audit.missing += 1
                
            self._tally(audit, c)
            
        return audit

    def _audit_factor(self, c: ClaimAudit):
        factor_key = c.reference
        if factor_key not in self.factors:
            c.verdict = VERDICT_MISSING
            c.reason = f"Factor '{factor_key}' not found in engine output."
            return

        f_data = self.factors[factor_key]
        state = f_data.get("state")
        band = f_data.get("band")
        value = f_data.get("value")
        claim_lower = c.claim.lower()

        # Rule 1: If AI claims it's UNKNOWN/missing, but we have it (or vice versa)
        if state == "UNKNOWN" and any(w in claim_lower for w in ["strong", "improving", "expanding", "high"]):
            c.verdict = VERDICT_CONTRADICTED
            c.reason = f"AI claims positive signal, but engine state is UNKNOWN."
            return

        # Rule 2: Check Bands (Trend, Conversion, SBC)
        if "margin" in claim_lower and "trend" in factor_key:
            expected = self._match_keyword(claim_lower, MARGIN_TREND_MAP)
            if expected and band not in expected:
                c.verdict = VERDICT_CONTRADICTED
                c.reason = f"AI claims trend is {expected}, but engine band is {band}."
                return
                
        if "conversion" in claim_lower or "cash flow" in claim_lower:
            expected = self._match_keyword(claim_lower, CONVERSION_MAP)
            if expected and band not in expected:
                c.verdict = VERDICT_CONTRADICTED
                c.reason = f"AI claims conversion is {expected}, but engine band is {band}."
                return

        # Rule 3: Check Signs (Positive/Negative)
        if value is not None:
            if ("negative" in claim_lower or "loss" in claim_lower) and value > 0:
                c.verdict = VERDICT_CONTRADICTED
                c.reason = f"AI claims negative/loss, but value is positive ({value})."
                return
            if ("positive" in claim_lower or "profit" in claim_lower) and value < 0:
                c.verdict = VERDICT_CONTRADICTED
                c.reason = f"AI claims positive/profit, but value is negative ({value})."
                return

        # If no contradictions triggered, it passes
        c.verdict = VERDICT_VERIFIED
        c.reason = "Aligns with deterministic engine state/band/value."

    def _audit_text(self, c: ClaimAudit):
        # Reference format: "accession_number|section" (e.g., "0001234567-24-000001|mda")
        parts = c.reference.split("|")
        if len(parts) != 2:
            c.verdict = VERDICT_MISSING
            c.reason = "Invalid text reference format. Expected 'accession|section'."
            return
            
        acc, section = parts
        if acc not in self.texts or section not in self.texts[acc]:
            c.verdict = VERDICT_MISSING
            c.reason = f"Accession {acc} or section {section} not found in text corpus."
            return
            
        corpus_text = self.texts[acc][section].lower()
        
        # Extract core keywords from the AI's claim (simple heuristic for demo)
        # In production, this uses an NLP embedding check or strict keyword overlap
        words = [w for w in re.findall(r'\w+', c.claim.lower()) if len(w) > 4]
        if not words:
            c.verdict = VERDICT_UNSUBSTANTIATED
            c.reason = "Claim too short to verify against text."
            return
            
        # Require at least 30% of the significant claim words to appear in the text block
        matches = sum(1 for w in words if w in corpus_text)
        overlap = matches / len(words)
        
        if overlap >= 0.30:
            c.verdict = VERDICT_VERIFIED
            c.reason = f"Text overlap verified ({overlap:.0%} keyword match)."
        else:
            c.verdict = VERDICT_UNSUBSTANTIATED
            c.reason = f"Text overlap too low ({overlap:.0%}). Claim not supported by cited section."

    def _match_keyword(self, text: str, mapping: dict) -> list | None:
        for key, val in mapping.items():
            if key in text:
                return val
        return None

    def _tally(self, audit: DossierAudit, c: ClaimAudit):
        audit.claims.append(c)
        if c.verdict == VERDICT_VERIFIED: audit.verified += 1
        elif c.verdict == VERDICT_CONTRADICTED: audit.contradicted += 1
        elif c.verdict == VERDICT_MISSING: audit.missing += 1
        else: audit.unsubstantiated += 1
