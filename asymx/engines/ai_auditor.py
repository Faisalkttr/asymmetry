"""AI Evidence Auditor — policy ai-v1.1 (1 Jan 2027).

Enforces the client mandate: AI-generated interpretations must never override
verified financial facts or deterministic calculations. Every material claim in
an AI-generated dossier must be backed by a deterministic factor or a specific
filing citation that genuinely supports the claim.

Verdicts per claim:
  VERIFIED           - positive deterministic check matched, or immaterial filing
                       claim with sufficient keyword overlap
  CONTRADICTED       - claim directly opposes the underlying data (sign, band,
                       state, or period-context mismatch)
  UNSUBSTANTIATED    - no positive check matched; overlap alone cannot verify
                       a material filing claim (PROVISIONAL_UNVALIDATED)
  MISSING_SOURCE     - referenced factor or text accession/section not present
  PERIOD_MISMATCH    - claim's period_end differs from cited record's period_end

Gate (hard, client letter 1 Jan 2027):
  rank() returns RANK_ELIGIBLE iff
    * zero CONTRADICTED claims
    * zero unsupported material claims (UNSUBSTANTIATED / MISSING / PERIOD_MISMATCH
      on a material claim)
    * verified_share >= VERIFIED_SHARE_FLOOR (0.70)
  Otherwise NO_RANK. There is no intermediate "approved" state.

Default verdict is UNSUBSTANTIATED, never VERIFIED by silence. A claim that
survives without triggering any positive check is unsubstantiated, not verified.

Overlap threshold (0.30 keyword match) is PROVISIONAL_UNVALIDATED until
calibrated against the layer_a_text corpus. Material claims cannot verify on
overlap alone; immaterial claims can.

Bull and Bear agents must remain independent (client letter). This auditor
does not distinguish them; it applies the same gate to both.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

POLICY_VERSION = "ai-v1.1"
VERIFIED_SHARE_FLOOR = 0.70
OVERLAP_THRESHOLD = 0.30
OVERLAP_THRESHOLD_STATUS = "PROVISIONAL_UNVALIDATED"

VERIFIED = "VERIFIED"
CONTRADICTED = "CONTRADICTED"
UNSUBSTANTIATED = "UNSUBSTANTIATED"
MISSING = "MISSING_SOURCE"
PERIOD_MISMATCH = "PERIOD_CONTEXT_MISMATCH"

RANK_ELIGIBLE = "RANK_ELIGIBLE"
NO_RANK = "NO_RANK"

MARGIN_WORDS = {"expanding": "IMPROVING", "improving": "IMPROVING",
                "contracting": "DETERIORATING", "deteriorating": "DETERIORATING",
                "stable": "STABLE"}
CONVERSION_WORDS = {"strong": "STRONG", "weak": "WEAK", "poor": "WEAK",
                    "adequate": "ADEQUATE"}
SBC_WORDS = {"high": "HIGH", "watch": "WATCH"}


@dataclass
class ClaimAudit:
    claim: str
    source_type: str
    reference: str
    material: bool = True
    verdict: str = UNSUBSTANTIATED
    reason: str = "no positive check matched"


@dataclass
class DossierAudit:
    ticker: str
    claims: list = field(default_factory=list)

    @property
    def total(self): return len(self.claims)

    @property
    def verified(self): return sum(1 for c in self.claims if c.verdict == VERIFIED)

    @property
    def contradicted(self): return sum(1 for c in self.claims if c.verdict == CONTRADICTED)

    @property
    def missing(self): return sum(1 for c in self.claims if c.verdict == MISSING)

    @property
    def period_mismatch(self): return sum(1 for c in self.claims if c.verdict == PERIOD_MISMATCH)

    @property
    def unsubstantiated(self):
        return sum(1 for c in self.claims if c.verdict == UNSUBSTANTIATED)

    def unsupported_material(self):
        """Material claims that did not verify: UNSUBSTANTIATED, MISSING, or
        PERIOD_MISMATCH on a material claim. The gate refuses these."""
        return [c.claim for c in self.claims
                if c.material and c.verdict in (UNSUBSTANTIATED, MISSING, PERIOD_MISMATCH)]

    @property
    def verified_share(self):
        return (self.verified / self.total) if self.total else 0.0

    def rank(self):
        if self.total == 0 or self.contradicted or self.unsupported_material():
            return NO_RANK
        return RANK_ELIGIBLE if self.verified_share >= VERIFIED_SHARE_FLOOR else NO_RANK

    def to_dict(self):
        return dict(ticker=self.ticker, policy_version=POLICY_VERSION,
                    rank=self.rank(),
                    summary=dict(total=self.total, verified=self.verified,
                                 contradicted=self.contradicted, missing=self.missing,
                                 period_mismatch=self.period_mismatch,
                                 unsubstantiated=self.unsubstantiated,
                                 verified_share=round(self.verified_share, 4)),
                    overlap_threshold_status=OVERLAP_THRESHOLD_STATUS,
                    claims=[dict(claim=c.claim, source=c.source_type, ref=c.reference,
                                 material=c.material, verdict=c.verdict, reason=c.reason)
                            for c in self.claims])


class EvidenceAuditor:
    def __init__(self, factor_results: dict, text_corpus: dict):
        """
        factor_results: output from quality_rules.evaluate_tier1
            e.g. {'accruals': {'state': 'AVAILABLE', 'band': 'NONE'}}
        text_corpus: {accession: {"mda": str, "risks": str, "period_end": str}}
        """
        self.factors = factor_results or {}
        self.texts = text_corpus or {}

    def audit_dossier(self, ticker: str, ai_output: dict) -> DossierAudit:
        audit = DossierAudit(ticker=ticker)
        for cd in ai_output.get("evidence_claims", []):
            c = ClaimAudit(claim=cd.get("claim", ""),
                           source_type=cd.get("source_type", ""),
                           reference=cd.get("reference", ""),
                           material=cd.get("material", True))
            if c.source_type == "DETERMINISTIC_FACTOR":
                self._audit_factor(c)
            elif c.source_type == "FILING_TEXT":
                self._audit_text(c, cd)
            else:
                c.verdict = MISSING
                c.reason = f"unknown source type {c.source_type!r}"
            audit.claims.append(c)
        return audit

    def _audit_factor(self, c: ClaimAudit):
        f = self.factors.get(c.reference)
        if f is None:
            c.verdict = MISSING
            c.reason = f"factor {c.reference!r} absent from engine output"
            return
        state, band, value = f.get("state"), f.get("band"), f.get("value")
        low = c.claim.lower()

        # Rule 1: UNKNOWN state + positive signal claim = CONTRADICTED
        if state == "UNKNOWN" and any(w in low for w in
                                      ("strong", "improving", "expanding", "high", "healthy")):
            c.verdict = CONTRADICTED
            c.reason = "positive signal claimed while engine state is UNKNOWN"
            return

        # Rule 2: band match / mismatch for trend, conversion, sbc
        for words, table in ((MARGIN_WORDS, "trend"), (CONVERSION_WORDS, "conversion"),
                             (SBC_WORDS, "sbc")):
            hit = next((b for w, b in words.items() if w in low), None)
            if hit and table in c.reference:
                if band == hit:
                    c.verdict = VERIFIED
                    c.reason = f"band {band} matches claim"
                else:
                    c.verdict = CONTRADICTED
                    c.reason = f"claim implies band {hit}, engine band {band}"
                return

        # Rule 3: sign contradiction
        if value is not None and ("negative" in low or "loss" in low) and value > 0:
            c.verdict = CONTRADICTED
            c.reason = f"claim says negative/loss, value {value} positive"
            return
        if value is not None and ("positive" in low or "profit" in low) and value < 0:
            c.verdict = CONTRADICTED
            c.reason = f"claim says positive/profit, value {value} negative"
            return
        if value is not None and ("negative" in low or "loss" in low) and value < 0:
            c.verdict = VERIFIED
            c.reason = f"claim says negative/loss, value {value} negative"
            return
        if value is not None and ("positive" in low or "profit" in low) and value > 0:
            c.verdict = VERIFIED
            c.reason = f"claim says positive/profit, value {value} positive"
            return

        # Rule 4: UNKNOWN state + absence claim = VERIFIED
        if state == "UNKNOWN" and ("unknown" in low or "not disclosed" in low or "no data" in low):
            c.verdict = VERIFIED
            c.reason = "claim of absence matches UNKNOWN state"
            return

        # No positive check matched: never VERIFIED by silence
        c.verdict = UNSUBSTANTIATED
        c.reason = "no positive deterministic check matched the claim"

    def _audit_text(self, c: ClaimAudit, cd):
        parts = c.reference.split("|")
        if len(parts) != 2:
            c.verdict = MISSING
            c.reason = "reference must be 'accession|section'"
            return
        acc, section = parts
        rec = self.texts.get(acc)
        if rec is None or section not in rec:
            c.verdict = MISSING
            c.reason = f"accession {acc} or section {section} not in corpus"
            return

        # Period-context check: claim's period must match cited record's period
        want_period = cd.get("period_end") if isinstance(cd, dict) else None
        if want_period and rec.get("period_end") and rec["period_end"] != want_period:
            c.verdict = PERIOD_MISMATCH
            c.reason = (f"claim period {want_period} vs cited record period "
                        f"{rec['period_end']}")
            return

        words = [w for w in re.findall(r"\w+", c.claim.lower()) if len(w) > 4]
        if not words:
            c.reason = "claim too short to verify"
            return
        corpus = rec[section].lower()
        overlap = sum(1 for w in words if w in corpus) / len(words)

        if overlap >= OVERLAP_THRESHOLD and not c.material:
            c.verdict = VERIFIED
            c.reason = f"overlap {overlap:.0%} (immaterial claim)"
        elif overlap >= OVERLAP_THRESHOLD:
            c.verdict = UNSUBSTANTIATED
            c.reason = (f"overlap {overlap:.0%} meets provisional threshold but overlap "
                        f"alone cannot verify a material claim "
                        f"({OVERLAP_THRESHOLD_STATUS})")
        else:
            c.reason = f"overlap {overlap:.0%} below provisional threshold"
