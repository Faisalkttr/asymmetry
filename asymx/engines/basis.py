"""TTM basis-consistency guard — policy quality-v1.1 (client approved 17 Dec 2026).

Decision A (18 Dec): relative materiality safeguard.
  M = max($100,000, 0.5% * Scale)
  Scale mapping:
    Revenue tags, NI, SBC, EBIT -> Revenue
    Assets -> Assets
    OCF, Capex -> Revenue (fallback Assets)

Zero-branch fix (18 Dec): BASIS_ZERO_CHANGE fires only when one side is
effectively zero (<= ZERO_TOLERANCE_USD) and the other is material (>= M).
A pair that merely straddles M (4.9M vs 5.1M with M=5M) is NOT a zero-to-material
change and must not block. Reported by reviewer; defect was in the m1 != m2 test.

Magnitude branch UNCHANGED pending client Decision D (pair-based vs
difference-based blocking for mixed-materiality pairs).

Safeguard 2: sub-material ratio discrepancies (>=1.5x, values below M) are
warnings and never block. Safeguard 3: verification states; never resolve by
newest accession. Comparison scope = selection scope (lowest form tier only).
PIT: only observations filed on or before as-of are considered.
Determinism: sorted observations and entries; shuffled input identical output.
No new ingestion, no storage.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from decimal import Decimal

POLICY_VERSION = "quality-v1.1"
RATIO_THRESHOLD = Decimal("1.5")
BASE_MATERIALITY_USD = Decimal("100000")
RELATIVE_MATERIALITY_PCT = Decimal("0.005")  # 0.5%
ZERO_TOLERANCE_USD = Decimal("1000")         # rounding-around-zero; provisional

UNVERIFIED = "UNVERIFIED_DISCONTINUITY"
VERIFIED_RESTATEMENT = "VERIFIED_RESTATEMENT"
VERIFIED_ENTITY_CHANGE = "VERIFIED_ENTITY_CHANGE"
VERIFIED_TAGGING_ERROR = "VERIFIED_TAGGING_ERROR"
VERIFIED_PRESENTATION_CHANGE = "VERIFIED_PRESENTATION_CHANGE"

FLAG_CHANGE = "BASIS_CHANGE_SUSPECTED"
FLAG_SIGN = "BASIS_SIGN_CHANGE"
FLAG_ZERO = "BASIS_ZERO_CHANGE"
FLAG_WARNING_SUB_MATERIAL = "BASIS_WARNING_SUB_MATERIAL"  # never blocks

REASON_TTM = "TTM_BASIS_MAY_DIFFER"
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

VERIFICATIONS: dict = {
    ("1009829", "RevenueFromContractWithCustomerExcludingAssessedTax",
     "2025-01-01", "2025-12-31"): dict(
        status=VERIFIED_TAGGING_ERROR,
        exclude_accessions=["0001185185-26-001667"],
        evidence=("Q1-2026 10-Q (jakk10q033126.htm, p.3) presents only 'Three Months "
                  "Ended March 31' columns: 2026 $106,676K, 2025 $113,253K; it contains "
                  "no twelve-month column. The 113,253,000 fact tagged to period "
                  "2025-01-01..2025-12-31 in accession 0001185185-26-001667 is the "
                  "Q1-2025 comparative mis-contexted as the FY2025 annual period. "
                  "FY2025 revenue per 10-K 0001185185-26-000723 is 570,671,000 and "
                  "reconciles to the quarter sum 113,253+119,094+211,210+127,114 (K). "
                  "Verified against the filing 18 Dec 2026."),
    ),
}

TIER1_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A",
                         "10-Q", "10-Q/A", "10-QT", "10-QT/A"})
TIER2_FORMS = frozenset({"8-K", "8-K/A"})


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


def _num(v):
    if v is None:
        return None
    f = float(v)
    return None if f != f or f in (float("inf"), float("-inf")) else f


def comparison_key(r):
    return (_key(r.get("cik")), _key(r.get("taxonomy")), _key(r.get("tag")),
            _key(r.get("unit")), _s(r.get("period_start")), _s(r.get("period_end")),
            _key(r.get("dimension_key")))


def compute_materiality(scale_value):
    if scale_value is None or scale_value <= 0:
        return BASE_MATERIALITY_USD
    return max(BASE_MATERIALITY_USD, scale_value * RELATIVE_MATERIALITY_PCT)


def compare(v1, v2, materiality=BASE_MATERIALITY_USD):
    """(kind, ratio, is_blocking).

    Zero-branch: FLAG_ZERO only when one side is effectively zero
    (<= ZERO_TOLERANCE_USD) and the other is material (>= materiality).
    Sign-branch: material sign reversal (both sides material).
    Magnitude-branch: >=1.5x blocks when both sides material; otherwise warning.
    """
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
        if m1 and m2:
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

    def to_dict(self):
        return dict(cik=self.cik, tag=self.tag, unit=self.unit,
                    period_start=self.period_start, period_end=self.period_end,
                    dimension_key=self.dimension_key, kinds=list(self.kinds),
                    pairs=list(self.pairs), filed_dates=list(self.filed_dates),
                    verification_status=self.status, verification=dict(self.verification),
                    compared_tier=self.compared_tier, forms=list(self.forms),
                    scale_used=_num(self.scale_used), materiality_used=_num(self.materiality_used))


class BasisRegistry:
    def __init__(self, entries):
        self._e = {}
        for e in entries:
            self._e[(_key(e.tag), _key(e.unit), _s(e.period_start), _s(e.period_end))] = e

    def __len__(self):
        return len(self._e)

    def entries(self):
        return list(self._e.values())

    def n_blocking(self):
        """Keys with at least one blocking flag."""
        return sum(1 for e in self._e.values()
                   if any(k != FLAG_WARNING_SUB_MATERIAL for k in e.kinds))

    def n_warning_only(self):
        """Keys carrying only the non-blocking sub-material warning."""
        return len(self._e) - self.n_blocking()

    def as_dict(self):
        return [e.to_dict() for e in self.entries()]

    def _get(self, tag, period_start, period_end, unit):
        return self._e.get((_key(tag), _key(unit), _s(period_start), _s(period_end)))

    def blocking(self, tag, period_start, period_end, unit="USD", filed_at=None):
        e = self._get(tag, period_start, period_end, unit)
        if e is None:
            return None
        blocking_flags = [k for k in e.kinds if k != FLAG_WARNING_SUB_MATERIAL]
        if not blocking_flags:
            return None
        if e.status == VERIFIED_RESTATEMENT:
            cf = _s(e.verification.get("consistent_from"))
            if cf and filed_at is not None and _s(filed_at) >= cf:
                return None
            return REASON_INCOMPLETE
        if e.status == VERIFIED_ENTITY_CHANGE:
            return REASON_BOUNDARY
        return REASON_TTM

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


def scan(rows, asof, scales=None, verifications=None):
    ver = VERIFICATIONS if verifications is None else verifications
    asof_s = _s(asof)
    groups = {}
    for r in rows:
        if not r.get("filed_at") or _s(r["filed_at"]) > asof_s:
            continue
        if _key(r.get("dimension_key")) != "":
            continue
        if _key(r.get("unit")) != "USD":
            continue
        if r.get("value") is None:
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
        scale_val = None
        if scales and cik in scales:
            c_scales = scales[cik]
            cat = SCALE_CATEGORIES.get(tag)
            if cat == "revenue":
                scale_val = c_scales.get("revenue")
            elif cat == "assets":
                scale_val = c_scales.get("assets")
            elif cat == "revenue_or_assets":
                scale_val = c_scales.get("revenue") or c_scales.get("assets")
        materiality = compute_materiality(scale_val)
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
                             scale_used=_num(scale_val), materiality_used=_num(materiality)))
    return BasisRegistry(entries)