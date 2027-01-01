"""D4 (client letter 19 Dec, quality-v1.2): root-cause attribution for basis discontinuities.

Every verified discontinuity must say WHY it happened, from a closed taxonomy, with its
evidence and a regression test that keeps it fixed. A cause is never guessed: unresolved cases
are UNDETERMINED, which keeps the discontinuity blocking. Causes can be multiple.
An exclusion removes ONE observation (accession + concept + period), never a whole accession.

Pure data and validation; no database access."""
from __future__ import annotations
import os, re
from dataclasses import dataclass, field

FILER_TAGGING = "FILER_TAGGING"
OUR_EXTRACTION = "OUR_EXTRACTION"
ACCOUNTING_CHANGE = "ACCOUNTING_CHANGE"
PRESENTATION_CHANGE = "PRESENTATION_CHANGE"
REPORTING_ENTITY_CHANGE = "REPORTING_ENTITY_CHANGE"
UNDETERMINED = "UNDETERMINED"
CAUSES = (FILER_TAGGING, OUR_EXTRACTION, ACCOUNTING_CHANGE, PRESENTATION_CHANGE,
          REPORTING_ENTITY_CHANGE, UNDETERMINED)

VERIFIED_STATUSES = ("VERIFIED_RESTATEMENT", "VERIFIED_ENTITY_CHANGE",
                     "VERIFIED_TAGGING_ERROR", "VERIFIED_PRESENTATION_CHANGE")
STATUSES = ("UNVERIFIED_DISCONTINUITY",) + VERIFIED_STATUSES

# Which causes are consistent with which verification status.
STATUS_CAUSES = {
    "VERIFIED_TAGGING_ERROR": {FILER_TAGGING, OUR_EXTRACTION},
    "VERIFIED_PRESENTATION_CHANGE": {PRESENTATION_CHANGE},
    "VERIFIED_ENTITY_CHANGE": {REPORTING_ENTITY_CHANGE},
    "VERIFIED_RESTATEMENT": {ACCOUNTING_CHANGE, FILER_TAGGING, PRESENTATION_CHANGE},
}


class AttributionError(ValueError):
    pass


@dataclass
class Attribution:
    cik: str
    xbrl_concept: str                 # tag, or "*" for a company-wide cause
    period_start: str
    period_end: str
    causes: list
    source_accessions: list
    evidence: str
    verification_status: str
    corrective_action: str
    regression_test_id: str           # "tests/<file>.py::<test_function>"
    excluded_observation: dict | None = None   # {"accession","concept","period_start","period_end"}

    def key(self):
        return (str(self.cik), self.xbrl_concept, self.period_start or "", self.period_end or "")

    def to_dict(self):
        return dict(cik=self.cik, xbrl_concept=self.xbrl_concept, period_start=self.period_start,
                    period_end=self.period_end, causes=list(self.causes),
                    source_accessions=list(self.source_accessions), evidence=self.evidence,
                    verification_status=self.verification_status,
                    corrective_action=self.corrective_action,
                    regression_test_id=self.regression_test_id,
                    excluded_observation=self.excluded_observation)


_TEST_ID = re.compile(r"^tests/[A-Za-z0-9_]+\.py::test_[A-Za-z0-9_]+$")


def validate(a: Attribution):
    """Raises AttributionError listing every problem; returns the record when clean."""
    bad = []
    if not a.causes:
        bad.append("at least one cause is required")
    unknown = [c for c in a.causes if c not in CAUSES]
    if unknown:
        bad.append(f"unknown cause(s) {unknown}; allowed {list(CAUSES)}")
    if len(set(a.causes)) != len(a.causes):
        bad.append("duplicate causes")
    if UNDETERMINED in a.causes and len(a.causes) > 1:
        bad.append("UNDETERMINED cannot be combined with a named cause")
    if a.verification_status not in STATUSES:
        bad.append(f"unknown verification status {a.verification_status!r}")
    if not a.cik or not a.xbrl_concept:
        bad.append("cik and xbrl_concept are required")
    if not a.source_accessions or not all(str(x).strip() for x in a.source_accessions):
        bad.append("source accession(s) required")
    if not (a.evidence or "").strip():
        bad.append("evidence required")
    if not (a.corrective_action or "").strip():
        bad.append("corrective action required (state 'none, source data is correct' if so)")
    if not _TEST_ID.match(a.regression_test_id or ""):
        bad.append("regression_test_id must look like tests/<file>.py::test_<name>")
    if a.verification_status in VERIFIED_STATUSES:
        if UNDETERMINED in a.causes:
            bad.append("a verified discontinuity cannot be UNDETERMINED")
        ok = STATUS_CAUSES[a.verification_status]
        if a.causes and not set(a.causes) & ok and UNDETERMINED not in a.causes:
            bad.append(f"{a.verification_status} needs one of {sorted(ok)}, got {a.causes}")
    else:
        if UNDETERMINED not in a.causes:
            bad.append("an UNVERIFIED discontinuity can only carry UNDETERMINED")
    x = a.excluded_observation
    if x is not None:
        for f in ("accession", "concept", "period_start", "period_end"):
            if not x.get(f):
                bad.append(f"exclusion must name {f}: one observation, never a whole accession")
        if x.get("accession") and x["accession"] not in a.source_accessions:
            bad.append("excluded accession must be one of the source accessions")
        if a.verification_status not in ("VERIFIED_TAGGING_ERROR", "VERIFIED_PRESENTATION_CHANGE",
                                         "VERIFIED_ENTITY_CHANGE"):
            bad.append("only a tagging, presentation or entity verification may exclude an observation")
    if bad:
        raise AttributionError("; ".join(bad))
    return a


def regression_test_exists(test_id, root=None):
    """True if the named test function is really defined in the named file."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path, _, name = test_id.partition("::")
    full = os.path.join(root, path)
    if not os.path.isfile(full):
        return False
    return re.search(rf"^def {re.escape(name)}\(", open(full).read(), re.M) is not None


# ---- the registry --------------------------------------------------------------------------
ATTRIBUTIONS: list = [
    Attribution(
        cik="1009829", xbrl_concept="RevenueFromContractWithCustomerExcludingAssessedTax",
        period_start="2025-01-01", period_end="2025-12-31",
        causes=[FILER_TAGGING],
        source_accessions=["0001185185-26-001667", "0001185185-26-000723"],
        evidence=("Q1-2026 10-Q (jakk10q033126.htm, p.3) presents only three-month columns; the "
                  "113,253,000 fact tagged to FY2025 is the Q1-2025 comparative placed in the "
                  "annual context. FY2025 revenue per 10-K 0001185185-26-000723 is 570,671,000 "
                  "and reconciles to the four quarters. Verified 18 Dec 2026."),
        verification_status="VERIFIED_TAGGING_ERROR",
        corrective_action=("Exclude the single mis-contexted observation from this key; the 10-K "
                           "value stands. Source filing is wrong, our extraction is correct."),
        regression_test_id="tests/test_attribution.py::test_jakk_fy2025_tagging_error_excludes_one_observation",
        excluded_observation=dict(accession="0001185185-26-001667",
                                  concept="RevenueFromContractWithCustomerExcludingAssessedTax",
                                  period_start="2025-01-01", period_end="2025-12-31"),
    ),
    Attribution(
        cik="1567900", xbrl_concept="*", period_start="", period_end="",
        causes=[REPORTING_ENTITY_CHANGE],
        source_accessions=["0001628280-26-073547"],
        evidence=("Form 10-Q for 2026-09-30, Notes 1 and 4: reverse recapitalization, REalloys is "
                  "the accounting acquirer, not an ASC 805 business combination; history is a "
                  "continuation of REalloys. One event, one cause: the Blackbox.io consolidation window "
                  "(2026-02-25 to 2026-05-05) is recorded as a dated caveat in the continuity "
                  "segment, not as a second cause. Reviewed 19 Dec 2026."),
        verification_status="VERIFIED_ENTITY_CHANGE",
        corrective_action=("Continuity segment at the 2026-02-24 boundary: predecessor and "
                           "successor rows are never compared with each other."),
        regression_test_id="tests/test_continuity_segments.py::test_successor_evaluation_excludes_predecessor",
    ),
    Attribution(
        cik="1124105", xbrl_concept="NetCashProvidedByUsedInOperatingActivities",
        period_start="2025-01-01", period_end="2025-09-30",
        causes=[REPORTING_ENTITY_CHANGE],
        source_accessions=["0001193125-26-450334"],
        evidence=("Q3 2026 10-Q filed 2026-11-06 retrospectively recasts prior periods for a "
                  "common-control merger; 2025 YTD CFO +6.6M standalone to -10.2M consolidated. "
                  "Developer filing review 1 Jan 2027."),
        verification_status="VERIFIED_ENTITY_CHANGE",
        corrective_action=("Boundary 2026-11-06 recorded; accruals remains UNKNOWN "
                           "(boundary crossed) per client certification condition."),
        regression_test_id="tests/test_attribution.py::test_gyre_cfo_entity_change_registered",
    ),
]


def registry_by_key(items=None):
    out = {}
    for a in (ATTRIBUTIONS if items is None else items):
        validate(a)
        if a.key() in out:
            raise AttributionError(f"duplicate attribution for {a.key()}")
        out[a.key()] = a
    return out


def causes_for(cik, tag, period_start, period_end, items=None):
    """Causes on record for a key, or [UNDETERMINED] when nothing is registered. Never guesses."""
    reg = registry_by_key(items)
    a = reg.get((str(cik), tag, period_start or "", period_end or "")) or reg.get((str(cik), "*", "", ""))
    return list(a.causes) if a else [UNDETERMINED]
