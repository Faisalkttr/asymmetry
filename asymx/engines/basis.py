"""TTM basis-consistency guard — policy quality-v1.2 (v1.1 + D1-D11).

Continuity segments (19 Dec): a verified reporting-entity change defines a
boundary. An evaluation as of a date BEFORE the boundary uses the predecessor
segment; on/after it uses the successor segment. Rows from the other segment
are excluded, so a TTM is never built across incompatible reporting entities.
Historical evaluations are unchanged: before the boundary they see exactly the
predecessor rows they saw before.

Decision A: M = max($100,000, 0.5% * Scale). Zero-branch fires only when one side
is effectively zero and the other material. Sub-material ratio discrepancies are
warnings and never block. Magnitude branch pending client Decision D.
Comparison scope = selection scope (lowest form tier only). PIT preserved.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from decimal import Decimal

POLICY_VERSION = "quality-v1.2"
RATIO_THRESHOLD = Decimal("1.5")
BASE_MATERIALITY_USD = Decimal("100000")
RELATIVE_MATERIALITY_PCT = Decimal("0.005")
ZERO_TOLERANCE_USD = Decimal("1000")

UNVERIFIED = "UNVERIFIED_DISCONTINUITY"
VERIFIED_RESTATEMENT = "VERIFIED_RESTATEMENT"
VERIFIED_ENTITY_CHANGE = "VERIFIED_ENTITY_CHANGE"
VERIFIED_TAGGING_ERROR = "VERIFIED_TAGGING_ERROR"
VERIFIED_PRESENTATION_CHANGE = "VERIFIED_PRESENTATION_CHANGE"

FLAG_CHANGE = "BASIS_CHANGE_SUSPECTED"
FLAG_SIGN = "BASIS_SIGN_CHANGE"
FLAG_ZERO = "BASIS_ZERO_CHANGE"
FLAG_WARNING_SUB_MATERIAL = "BASIS_WARNING_SUB_MATERIAL"

REASON_TTM = "TTM_BASIS_MAY_DIFFER"
# D6/D10 (client, quality-v1.2): how the materiality scale was obtained.
SCALE_PERIOD_MATCHED = "PERIOD_MATCHED"      # scale taken from the same historical period
SCALE_CURRENT_FALLBACK = "CURRENT_FALLBACK"  # today's scale applied to a historical period
SCALE_NONE = "NONE"                          # no scale at all; $100,000 floor only
REASON_SCALE_UNVERIFIED = "MATERIALITY_SCALE_UNVERIFIED"
REASON_ASSETS = "BASIS_MIXED_IN_AVERAGE"
REASON_INCOMPLETE = "BASIS_REPLACEMENT_INCOMPLETE"
REASON_BOUNDARY = "ENTITY_CHANGE_BOUNDARY_CROSSED"

SCALE_CATEGORIES = {
    "Revenues": "revenue", "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "RevenueFromContractWithCustomerIncludingAssessedTax": "revenue", "SalesRevenueNet": "revenue",
    "NetIncomeLoss": "revenue", "ShareBasedCompensation": "revenue", "OperatingIncomeLoss": "revenue",
    "Assets": "assets",
    "NetCashProvidedByUsedInOperatingActivities": "revenue_or_assets",
    "PaymentsToAcquirePropertyPlantAndEquipment": "revenue_or_assets",
}

# Verified reporting-entity changes. Rows filed before the boundary belong to the
# predecessor and are excluded from successor-segment evaluations (and vice versa).
CONTINUITY_SEGMENTS: dict = {
    "1567900": dict(
        boundary_filed_at="2026-02-24",
        accounting_acquirer="REalloys Inc.",
        legal_acquirer="Blackboxstocks Inc.",
        predecessor="Blackboxstocks Inc.",
        successor="REalloys Inc.",
        treatment="reverse recapitalization; not ASC 805 business combination",
        evidence=("Form 10-Q for 2026-09-30, accession 0001628280-26-073547, Notes 1 and 4: "
                  "REalloys was the accounting acquirer; the transaction was not treated as "
                  "a business combination under ASC 805; the Company's historical financial "
                  "statements are a continuation of those of REalloys. Blackbox.io "
                  "consolidated 2026-02-25 to 2026-05-05 and deconsolidated 2026-05-05. "
                  "Reviewed against the filing 19 Dec 2026."),
        caveat=("9M 2026 includes Blackbox.io operations for 2026-02-25..2026-05-05; "
                "period-over-period growth is not like-for-like."),
    ),
}

VERIFICATIONS: dict = {
    ("1124105", "NetCashProvidedByUsedInOperatingActivities",
     "2025-01-01", "2025-09-30"): dict(
        status=VERIFIED_ENTITY_CHANGE,
        boundary_filed_at="2026-11-06",
        consistent_from="2026-11-06",
        evidence=("Q3 2026 10-Q (filed 2026-11-06, acc 0001193125-26-450334) retrospectively "
                  "recasts prior periods for a common-control merger (reporting entity change). "
                  "Original 2025 YTD CFO (+$6.6M) standalone; recast (-$10.2M) consolidates "
                  "acquired entity working-capital burn. Developer filing review 1 Jan 2027. "
                  "Factor remains UNKNOWN (boundary crossed) per client certification condition."),
    ),
    ("1009829", "RevenueFromContractWithCustomerExcludingAssessedTax",
     "2025-01-01", "2025-12-31"): dict(
        status=VERIFIED_TAGGING_ERROR,
        exclude_accessions=["0001185185-26-001667"],
        evidence=("Q1-2026 10-Q (jakk10q033126.htm, p.3) presents only 'Three Months Ended "
                  "March 31' columns: 2026 $106,676K, 2025 $113,253K; no twelve-month column. "
                  "The 113,253,000 fact tagged to 2025-01-01..2025-12-31 in that accession is "
                  "the Q1-2025 comparative mis-contexted as the FY2025 annual period. FY2025 "
                  "revenue per 10-K 0001185185-26-000723 is 570,671,000 and reconciles to "
                  "113,253+119,094+211,210+127,114 (K). Verified 18 Dec 2026."),
    ),
}

from asymx.forms import TIER1_FORMS, TIER2_FORMS, form_tier  # single source of truth


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _s(v):
    """DATES ONLY."""
    return "" if v is None else str(v)[:10]


def _key(v):
    return "" if v is None else str(v)


def _num(v):
    if v is None:
        return None
    f = float(v)
    return None if f != f or f in (float("inf"), float("-inf")) else f


def comparison_key(r):
    return (_key(r.get("cik")), _key(r.get("taxonomy")), _key(r.get("tag")),
            _key(r.get("unit")), _s(r.get("period_start")), _s(r.get("period_end")),
            _key(r.get("dimension_key")))


def segment_for(cik, asof):
    """'predecessor' / 'successor' / None. As-of aware, so a historical evaluation
    before the boundary still sees the predecessor entity it originally saw."""
    seg = CONTINUITY_SEGMENTS.get(_key(cik))
    if not seg:
        return None
    return "predecessor" if _s(asof) < _s(seg["boundary_filed_at"]) else "successor"


def in_segment(r, asof):
    seg = CONTINUITY_SEGMENTS.get(_key(r.get("cik")))
    if not seg:
        return True
    if not r.get("filed_at"):
        return False
    want = segment_for(r.get("cik"), asof)
    got = "predecessor" if _s(r["filed_at"]) < _s(seg["boundary_filed_at"]) else "successor"
    return want == got


def compute_materiality(scale_value):
    if scale_value is None:
        return BASE_MATERIALITY_USD
    scale_value = _dec(scale_value)            # callers may pass float, int or Decimal
    if scale_value <= 0:
        return BASE_MATERIALITY_USD
    return max(BASE_MATERIALITY_USD, scale_value * RELATIVE_MATERIALITY_PCT)


def compare(v1, v2, materiality=BASE_MATERIALITY_USD):
    """(kind, ratio, is_blocking)."""
    a, b = abs(_dec(v1)), abs(_dec(v2))
    m1, m2 = a >= materiality, b >= materiality
    z1, z2 = a <= ZERO_TOLERANCE_USD, b <= ZERO_TOLERANCE_USD
    if z1 and z2:
        return None, None, False
    ratio = max(a, b) / min(a, b) if min(a, b) > 0 else None
    if _dec(v1) * _dec(v2) < 0 and m1 and m2:
        return FLAG_SIGN, ratio, True
    if (z1 and m2) or (z2 and m1):
        return FLAG_ZERO, ratio, True
    if ratio is not None and ratio >= RATIO_THRESHOLD:
        # D1 (client, quality-v1.2): Block = (R >= 1.5) and (L >= M) and [(S >= M) or (|V1-V2| >= M)]
        # R, L, S use absolute values; V1, V2 keep their signs. min(a, b) > 0 here (the zero cases
        # returned above), so the ratio never divides by zero. Sign reversals between two
        # material values and zero-to-material changes keep their own branches above.
        larger, smaller = max(a, b), min(a, b)
        diff = abs(_dec(v1) - _dec(v2))
        if larger >= materiality and (smaller >= materiality or diff >= materiality):
            return FLAG_CHANGE, ratio, True
        return FLAG_WARNING_SUB_MATERIAL, ratio, False
    return None, None, False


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
    scale_used: float | None = None
    materiality_used: float | None = None
    segment: str | None = None
    scale_basis: str = SCALE_NONE
    scale_source: str = ""

    @property
    def scale_verified(self):
        return self.scale_basis == SCALE_PERIOD_MATCHED

    def to_dict(self):
        return dict(cik=self.cik, tag=self.tag, unit=self.unit,
                    period_start=self.period_start, period_end=self.period_end,
                    dimension_key=self.dimension_key, kinds=list(self.kinds),
                    pairs=list(self.pairs), filed_dates=list(self.filed_dates),
                    verification_status=self.status, verification=dict(self.verification),
                    compared_tier=self.compared_tier, forms=list(self.forms),
                    scale_used=_num(self.scale_used), materiality_used=_num(self.materiality_used),
                    segment=self.segment, scale_basis=self.scale_basis,
                    scale_source=self.scale_source, scale_verified=self.scale_verified)


class BasisRegistry:
    def __init__(self, entries, segments=None):
        self._e = {}
        for e in entries:
            self._e[(_key(e.tag), _key(e.unit), _s(e.period_start), _s(e.period_end))] = e
        self.segments = dict(segments or {})

    def __len__(self):
        return len(self._e)

    def entries(self):
        return list(self._e.values())

    def as_dict(self):
        return [e.to_dict() for e in self.entries()]

    # ---- blocking vs warning partition -----------------------------------
    # Every entry has >= 1 kind (scan skips empty groups), so each entry is
    # either blocking (any non-warning kind) or warning-only (all kinds
    # sub-material). Mutually exclusive and exhaustive:
    #     len(reg) == n_blocking() + n_warning_only()
    def blocking_entries(self):
        return [e for e in self._e.values()
                if any(k != FLAG_WARNING_SUB_MATERIAL for k in e.kinds)]

    def warning_entries(self):
        return [e for e in self._e.values()
                if e.kinds and all(k == FLAG_WARNING_SUB_MATERIAL for k in e.kinds)]

    def n_blocking(self):
        return len(self.blocking_entries())

    def n_warning_only(self):
        return len(self.warning_entries())

    def _get(self, tag, period_start, period_end, unit):
        return self._e.get((_key(tag), _key(unit), _s(period_start), _s(period_end)))

    def blocking(self, tag, period_start, period_end, unit="USD", filed_at=None):
        """Reason code if THIS observation's basis is unresolved, else None.
        Sub-material warnings never block."""
        e = self._get(tag, period_start, period_end, unit)
        if e is None:
            return None
        if not [k for k in e.kinds if k != FLAG_WARNING_SUB_MATERIAL]:
            return None
        if e.status == VERIFIED_RESTATEMENT:
            cf = _s(e.verification.get("consistent_from"))
            if cf and filed_at is not None and _s(filed_at) >= cf:
                return None
            return REASON_INCOMPLETE
        if e.status == VERIFIED_ENTITY_CHANGE:
            return REASON_BOUNDARY
        return REASON_TTM

    def scale_unverified(self, obs):
        """D10: True if any leg sits on a flagged key whose materiality scale was not
        period-matched. Applies to blocking AND warning entries: an unverified scale
        means the sub-material verdict itself cannot be trusted."""
        for o in obs:
            e = self._get(o.tag, o.period_start, o.period_end, o.unit)
            if e is not None and not e.scale_verified:
                return True
        return False

    def crosses_boundary(self, obs):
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


def scan(rows, asof, scales=None, verifications=None, segments=None):
    ver = VERIFICATIONS if verifications is None else verifications
    segs = CONTINUITY_SEGMENTS if segments is None else segments
    asof_s = _s(asof)
    groups, used_segments = {}, {}
    for r in rows:
        if not r.get("filed_at") or _s(r["filed_at"]) > asof_s:
            continue
        if _key(r.get("dimension_key")) != "":
            continue
        if _key(r.get("unit")) != "USD":
            continue
        if r.get("value") is None:
            continue
        cik = _key(r.get("cik"))
        seg = segs.get(cik)
        if seg:
            want = "predecessor" if asof_s < _s(seg["boundary_filed_at"]) else "successor"
            got = ("predecessor" if _s(r["filed_at"]) < _s(seg["boundary_filed_at"])
                   else "successor")
            used_segments[cik] = want
            if want != got:
                continue
        groups.setdefault(comparison_key(r), []).append(r)

    entries = []
    for key in sorted(groups):
        all_obs = sorted(groups[key],
                         key=lambda r: (_s(r["filed_at"]), _key(r.get("accession")),
                                        str(_dec(r["value"]))))
        tmin = min(form_tier(r) for r in all_obs)
        obs = [r for r in all_obs if form_tier(r) == tmin]
        if len(obs) < 2:
            continue
        cik, taxonomy, tag, unit, ps, pe, dim = key
        scale_val, scale_basis, scale_source = None, SCALE_NONE, ""
        if scales and cik in scales:
            c = scales[cik]
            resolver = c.get("resolver")
            if resolver is not None:
                # D6: period-matched, independent of the disputed observation itself
                scale_val, scale_basis, scale_source = resolver(tag, ps, pe)
            else:
                # legacy dict of CURRENT figures: never period-matched, so always labelled
                cat = SCALE_CATEGORIES.get(tag)
                if cat == "revenue":
                    scale_val = c.get("revenue")
                elif cat == "assets":
                    scale_val = c.get("assets")
                elif cat == "revenue_or_assets":
                    scale_val = c.get("revenue") or c.get("assets")
                if scale_val is not None:
                    scale_basis, scale_source = SCALE_CURRENT_FALLBACK, "current scale (legacy)"
        materiality = compute_materiality(scale_val)
        v = ver.get((cik, tag, ps, pe)) or {}
        status = v.get("status", UNVERIFIED)
        drop = {_key(x) for x in (v.get("exclude_accessions") or ())} if status in (
            VERIFIED_TAGGING_ERROR, VERIFIED_PRESENTATION_CHANGE, VERIFIED_ENTITY_CHANGE) else set()
        usable = [r for r in obs if _key(r.get("accession")) not in drop]
        if len(usable) < 2:
            continue
        kinds, pairs = set(), []
        for i in range(len(usable)):
            for j in range(i + 1, len(usable)):
                a, b = usable[i], usable[j]
                kind, ratio, is_blocking = compare(a["value"], b["value"], materiality)
                if kind is None:
                    continue
                kinds.add(kind)
                pairs.append(dict(
                    value_1=float(_dec(a["value"])), value_2=float(_dec(b["value"])),
                    accession_1=_key(a.get("accession")), accession_2=_key(b.get("accession")),
                    filed_1=_s(a["filed_at"]), filed_2=_s(b["filed_at"]),
                    form_1=_key(a.get("form")), form_2=_key(b.get("form")),
                    ratio=float(ratio) if ratio is not None else None,
                    kind=kind, is_blocking=is_blocking))
        if not kinds:
            continue
        entries.append(Entry(cik=cik, tag=tag, unit=unit, period_start=ps, period_end=pe,
                             dimension_key=dim, kinds=sorted(kinds), pairs=pairs[:6],
                             filed_dates=sorted({_s(r["filed_at"]) for r in usable}),
                             status=status, verification=dict(v), compared_tier=tmin,
                             forms=sorted({_key(r.get("form")) for r in usable}),
                             scale_used=_num(scale_val), materiality_used=_num(materiality),
                             segment=used_segments.get(cik),
                             scale_basis=scale_basis, scale_source=scale_source))
    return BasisRegistry(entries, segments=used_segments)
