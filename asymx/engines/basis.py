"""TTM basis-consistency guard — policy quality-v1.1 (client approved 17 Dec 2026).

A fact can be correctly reported, correctly stored and correctly retrieved, yet
still be wrong for the calculation it is used in. This module detects same-period
discontinuities across filings and blocks ONLY the calculations that depend on
them (Safeguard 2, dependency graph). Unaffected factors keep their evidence.

Safeguard 1  absolute-value ratio, explicit sign-reversal and zero-change handling,
             materiality floor so rounding near zero is not a discontinuity.
Safeguard 2  per-observation dependency resolution, never company-wide suppression.
Safeguard 3  verification states; a conflict is never resolved by newest accession.

COMPARISON SCOPE (18 Dec): within an economic key, only the lowest form tier
present is compared — the tier form precedence would select from. A DEF 14A
pay-versus-performance row that the engine can never select is not a dependency
of any calculation and must not create a blocking discontinuity. Proven case:
HPK 95,069,000 (10-K) vs 95,069,000,000 (DEF 14A 0001437749-26-014193), ratio 1000.
Tier-1 vs tier-1 restatements (ALOY, GYRE) still block.

PIT: only observations filed on or before the as-of date are considered. A later
filing cannot retroactively invalidate an earlier evaluation.

Determinism: observations sorted by (filed_at, accession, value) before pairing;
entries emitted in key order. Shuffled input gives identical output.

No new ingestion, no storage. Reads the same raw rows the engine already reads.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from decimal import Decimal

POLICY_VERSION = "quality-v1.1"
RATIO_THRESHOLD = Decimal("1.5")        # PROVISIONAL_UNVALIDATED (client approved)
MATERIALITY_USD = Decimal("100000")     # DEVELOPER PROPOSAL — not yet client-approved
UNITS_SCANNED = ("USD",)                # Tier 1 consumes USD facts only

# Must mirror asymx.pit / survival_rules. tests/test_basis_form_scope.py asserts agreement.
TIER1_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A",
                         "10-Q", "10-Q/A", "10-QT", "10-QT/A"})
TIER2_FORMS = frozenset({"8-K", "8-K/A"})

UNVERIFIED = "UNVERIFIED_DISCONTINUITY"
VERIFIED_RESTATEMENT = "VERIFIED_RESTATEMENT"
VERIFIED_ENTITY_CHANGE = "VERIFIED_ENTITY_CHANGE"
VERIFIED_TAGGING_ERROR = "VERIFIED_TAGGING_ERROR"
VERIFIED_PRESENTATION_CHANGE = "VERIFIED_PRESENTATION_CHANGE"
VERIFICATION_STATES = (UNVERIFIED, VERIFIED_RESTATEMENT, VERIFIED_ENTITY_CHANGE,
                       VERIFIED_TAGGING_ERROR, VERIFIED_PRESENTATION_CHANGE)

FLAG_CHANGE = "BASIS_CHANGE_SUSPECTED"
FLAG_SIGN = "BASIS_SIGN_CHANGE"
FLAG_ZERO = "BASIS_ZERO_CHANGE"

REASON_TTM = "TTM_BASIS_MAY_DIFFER"
REASON_ASSETS = "BASIS_MIXED_IN_AVERAGE"
REASON_INCOMPLETE = "BASIS_REPLACEMENT_INCOMPLETE"
REASON_BOUNDARY = "ENTITY_CHANGE_BOUNDARY_CROSSED"

# Human-verified determinations, recorded as code with a regression test — the same
# discipline as SPECIALIST_REIT_PENDING. No new table, no storage growth.
# Key: (cik, tag, period_start, period_end). Value: dict with "status" and, per status:
#   VERIFIED_RESTATEMENT         -> consistent_from: ISO filing date
#   VERIFIED_ENTITY_CHANGE       -> boundary_filed_at: ISO filing date
#   VERIFIED_TAGGING_ERROR       -> exclude_accessions: [accession, ...]
#   VERIFIED_PRESENTATION_CHANGE -> exclude_accessions: [accession, ...]
# Every entry must carry "evidence": accession(s) and the note that settled it.
# A restatement is declared PER PERIOD; a calculation unblocks only when every leg
# it uses sits on the declared basis.
VERIFICATIONS: dict = {}


def form_tier(r):
    f = str(r.get("form") or "").strip()
    if f in TIER1_FORMS:
        return 1
    if f in TIER2_FORMS:
        return 2
    return 3


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _s(v):
    """DATES ONLY: ISO yyyy-mm-dd. Never use on tags, accessions or other identity."""
    return "" if v is None else str(v)[:10]


def _key(v):
    """Identity fields, full length. Truncating these silently merges concepts."""
    return "" if v is None else str(v)


def comparison_key(r):
    """Client-mandated matching attributes. Dimension context must match, and only
    undimensioned facts feed Tier 1, so dimensioned rows are out of scope entirely.
    Same period_start and period_end implies the same fiscal-period interpretation."""
    return (_key(r.get("cik")), _key(r.get("taxonomy")), _key(r.get("tag")),
            _key(r.get("unit")), _s(r.get("period_start")), _s(r.get("period_end")),
            _key(r.get("dimension_key")))


def compare(v1, v2, materiality=MATERIALITY_USD):
    """(kind, ratio) or (None, None). Safeguard 1 in one place."""
    a, b = abs(_dec(v1)), abs(_dec(v2))
    m1, m2 = a >= materiality, b >= materiality
    if not m1 and not m2:
        return None, None                      # immaterial rounding around zero
    if m1 != m2:
        return FLAG_ZERO, None                 # zero-to-material / material-to-zero
    ratio = max(a, b) / min(a, b)
    if _dec(v1) * _dec(v2) < 0:
        return FLAG_SIGN, ratio                # material sign reversal always flags
    if ratio >= RATIO_THRESHOLD:
        return FLAG_CHANGE, ratio
    return None, None


@dataclass
class Entry:
    cik: str
    tag: str
    unit: str
    period_start: str
    period_end: str
    dimension_key: str
    kinds: list = field(default_factory=list)
    pairs: list = field(default_factory=list)
    filed_dates: list = field(default_factory=list)
    status: str = UNVERIFIED
    verification: dict = field(default_factory=dict)
    compared_tier: int = 1
    forms: list = field(default_factory=list)

    def to_dict(self):
        return dict(cik=self.cik, tag=self.tag, unit=self.unit,
                    period_start=self.period_start, period_end=self.period_end,
                    dimension_key=self.dimension_key, kinds=list(self.kinds),
                    pairs=list(self.pairs), filed_dates=list(self.filed_dates),
                    verification_status=self.status, verification=dict(self.verification),
                    compared_tier=self.compared_tier, forms=list(self.forms))


class BasisRegistry:
    def __init__(self, entries):
        self._e = {}
        for e in entries:
            self._e[(_key(e.tag), _key(e.unit), _s(e.period_start), _s(e.period_end))] = e

    def __len__(self):
        return len(self._e)

    def entries(self):
        return list(self._e.values())

    def as_dict(self):
        return [e.to_dict() for e in self.entries()]

    def _get(self, tag, period_start, period_end, unit):
        return self._e.get((_key(tag), _key(unit), _s(period_start), _s(period_end)))

    def blocking(self, tag, period_start, period_end, unit="USD", filed_at=None):
        """Reason code if THIS observation's basis is unresolved, else None.
        Dependency resolution happens here, per observation — never company-wide."""
        e = self._get(tag, period_start, period_end, unit)
        if e is None:
            return None
        if e.status == VERIFIED_RESTATEMENT:
            cf = _s(e.verification.get("consistent_from"))
            if cf and filed_at is not None and _s(filed_at) >= cf:
                return None                    # this leg is on the restated basis
            return REASON_INCOMPLETE
        if e.status == VERIFIED_ENTITY_CHANGE:
            return REASON_BOUNDARY
        return REASON_TTM

    def crosses_boundary(self, obs):
        """Safeguard 3: a calculation may draw on ONE continuity segment only."""
        for e in self._e.values():
            if e.status != VERIFIED_ENTITY_CHANGE:
                continue
            b = _s(e.verification.get("boundary_filed_at"))
            if not b:
                continue
            sides = {_s(o.filed_at) < b for o in obs
                     if o is not None and _key(o.tag) == e.tag}
            if len(sides) > 1:
                return True
        return False


def scan(rows, asof, materiality=MATERIALITY_USD, verifications=None):
    """Detect same-period discontinuities among observations visible at `asof`,
    comparing only within the form tier the engine would select from."""
    ver = VERIFICATIONS if verifications is None else verifications
    asof_s = _s(asof)
    groups = {}
    for r in rows:
        if not r.get("filed_at") or _s(r["filed_at"]) > asof_s:
            continue                            # PIT: later filings invisible
        if _key(r.get("dimension_key")) != "":
            continue                            # engine ignores dimensioned facts
        if _key(r.get("unit")) not in UNITS_SCANNED:
            continue
        if r.get("value") is None:
            continue
        groups.setdefault(comparison_key(r), []).append(r)

    entries = []
    for key in sorted(groups):                  # deterministic entry order
        all_obs = sorted(groups[key],
                         key=lambda r: (_s(r["filed_at"]), _key(r.get("accession")),
                                        str(_dec(r["value"]))))
        # Comparison scope = selection scope. A form the engine can never select
        # is not a dependency, so it cannot create a blocking discontinuity.
        tmin = min(form_tier(r) for r in all_obs)
        obs = [r for r in all_obs if form_tier(r) == tmin]
        if len(obs) < 2:
            continue
        cik, taxonomy, tag, unit, ps, pe, dim = key
        v = ver.get((cik, tag, ps, pe)) or {}
        status = v.get("status", UNVERIFIED)
        drop = {_key(x) for x in (v.get("exclude_accessions") or ())} if status in (
            VERIFIED_TAGGING_ERROR, VERIFIED_PRESENTATION_CHANGE) else set()
        usable = [r for r in obs if _key(r.get("accession")) not in drop]
        if len(usable) < 2:
            continue
        kinds, pairs = set(), []
        for i in range(len(usable)):
            for j in range(i + 1, len(usable)):
                a, b = usable[i], usable[j]
                kind, ratio = compare(a["value"], b["value"], materiality)
                if kind is None:
                    continue
                kinds.add(kind)
                pairs.append(dict(
                    value_1=float(_dec(a["value"])), value_2=float(_dec(b["value"])),
                    accession_1=_key(a.get("accession")), accession_2=_key(b.get("accession")),
                    filed_1=_s(a["filed_at"]), filed_2=_s(b["filed_at"]),
                    form_1=_key(a.get("form")), form_2=_key(b.get("form")),
                    ratio=float(ratio) if ratio is not None else None, kind=kind))
        if not kinds:
            continue
        entries.append(Entry(cik=cik, tag=tag, unit=unit, period_start=ps, period_end=pe,
                             dimension_key=dim, kinds=sorted(kinds), pairs=pairs[:6],
                             filed_dates=sorted({_s(r["filed_at"]) for r in usable}),
                             status=status, verification=dict(v),
                             compared_tier=tmin,
                             forms=sorted({_key(r.get("form")) for r in usable})))
    return BasisRegistry(entries)