"""Quality Engine — policy quality-v1.2 (supersedes v1.1 frozen 2026-12-17; client letters D1-D11, 19 Dec), Tier 1 factors.

Four states, never a score: AVAILABLE / PARTIAL / UNKNOWN / NOT_APPLICABLE.
A missing input is never zero. PARTIAL is never upgraded. Point-in-time throughout.

quality-v1.1 adds the TTM basis-consistency guard (asymx.engines.basis). Order of
evaluation is deliberate: input presence and currency FIRST, then basis, then
arithmetic, then magnitude guards. So a factor already UNKNOWN for a missing input
keeps that reason, and only factors whose own legs cross an unresolved basis change.

Thresholds carry PROVISIONAL_UNVALIDATED status: research conventions, not
calibrated probabilities. No retrospective adjustment because a company lands badly.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from asymx.engines.survival_rules import FactSet, _d, _num, ANNUAL
from asymx.engines import basis as B

FORMULA_VERSION = "quality-v1.2"
POLICY_FROZEN_AT = "2026-12-17"
THRESHOLD_STATUS = "PROVISIONAL_UNVALIDATED"
STATES = ("AVAILABLE", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE")

REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")
NI = "NetIncomeLoss"
OCF = "NetCashProvidedByUsedInOperatingActivities"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
EBIT = "OperatingIncomeLoss"
SBC = "ShareBasedCompensation"
ASSETS = "Assets"

CURRENT_MAX_AGE_DAYS = 200
ACCRUAL_FLAG = 0.10
ACCRUAL_IMPLAUSIBLE_ABS = 1.0
NEAR_ZERO_FRACTION = 0.01
CONVERSION_STRONG, CONVERSION_ADEQUATE = 1.0, 0.7
MARGIN_STABLE_BPS = 200
MARGIN_TREND_IMPLAUSIBLE_BPS = 100_000
UNUSUAL_MARGIN_LEVEL_ABS = 1.0
MIN_DIRECTION_POINTS, MIN_DURABILITY_POINTS = 3, 5
SBC_REV_WATCH, SBC_REV_HIGH = 0.10, 0.20
SBC_CFO_WATCH, SBC_CFO_HIGH = 0.20, 0.50
CFO_MIN_MEANINGFUL_USD = 1_000_000
IC_MIN_MEANINGFUL_USD = 10_000_000
IC_RECONCILIATION_MATERIALITY = 0.20

OPERATING_CASH_FLOOR_PCT_REVENUE = 0.02
STATUTORY_TAX_SENSITIVITIES = (0.15, 0.21, 0.30)
EFFECTIVE_TAX_RANGE = (0.0, 0.40)
INCREMENTAL_MIN_POINTS = 4
INCREMENTAL_DELTA_IC_FLOOR_PCT, INCREMENTAL_DELTA_IC_FLOOR_USD = 0.05, 10_000_000
LARGE_IC_CHANGE_PCT = 0.50
ROIC_BANDS = (0.15, 0.08)

SPECIALIST_REIT_PENDING: frozenset = frozenset({"INVH", "TRNO", "GTY"})
REIT_CANDIDATES_UNCONFIRMED = ()

TIER1_KEYS = ("accruals", "cfo_conversion", "fcf_conversion",
              "operating_margin_current", "operating_margin_trend",
              "sbc_revenue", "sbc_cfo")


@dataclass
class QState:
    state: str
    value: float | None = None
    band: str = "NONE"
    flags: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    raw_value: float | None = None
    calculation_valid: bool = False

    def primary_reason(self):
        return (self.flags or self.reasons or [""])[0]

    def to_dict(self):
        ev = {k: (_num(v) if isinstance(v, Decimal) else v) for k, v in self.evidence.items()}
        return dict(state=self.state, interpretation_status=self.state,
                    value=_num(self.value), raw_value=_num(self.raw_value),
                    calculation_valid=self.calculation_valid, band=self.band,
                    flags=list(self.flags), reasons=list(self.reasons),
                    reason=self.primary_reason(), policy_version=FORMULA_VERSION,
                    evidence=ev)


def _unknown(reasons, **ev):
    return QState("UNKNOWN", reasons=list(reasons), evidence=dict(ev))


def _src(o):
    return dict(accession=o.accession, filed_at=o.filed_at, period_end=o.period_end)


def assert_same_policy(a, b):
    va, vb = a.get("policy_version"), b.get("policy_version")
    if va != vb:
        raise ValueError(f"policy version mismatch: {va} vs {vb}")
    return True


def ic_classification_gate(ic):
    if ic is None:
        return False, "IC_MISSING"
    if ic <= 0:
        return False, "IC_NONPOSITIVE"
    if ic < Decimal(str(IC_MIN_MEANINGFUL_USD)):
        return False, "IC_BELOW_DE_MINIMIS"
    return True, ""


def reconcile_ic(ic_fin, ic_op):
    if ic_fin is None or ic_op is None or ic_fin == 0:
        return "RECONCILIATION_UNAVAILABLE", None
    diff = abs(ic_op - ic_fin) / abs(ic_fin)
    if diff > Decimal(str(IC_RECONCILIATION_MATERIALITY)):
        return "INVESTED_CAPITAL_RECONCILIATION_WARNING", _num(diff)
    return "OK", _num(diff)


# ---- shared readers -------------------------------------------------------
def _current_ttm(fs, tag):
    """(obs, reasons, annual_only). Current = ends within CURRENT_MAX_AGE_DAYS of as-of."""
    o, why, parts = fs.ttm(tag)
    if o is None:
        return None, [f"{tag}: {why}"], False
    if fs.age(o) > CURRENT_MAX_AGE_DAYS:
        return None, [f"{tag}: latest period ended {o.period_end}, older than {CURRENT_MAX_AGE_DAYS} days"], False
    return o, [], len(parts) == 1


def ttm_diagnosis(fs, tag):
    """Why a TTM could not be built: the annual and current-YTD legs found and every duration
    fact for the tag, so a human can see what the prior-year leg should have matched."""
    o, why, parts = fs.ttm(tag)
    if why != "prior_ytd_missing":
        return None
    a, y = parts[0], parts[1]
    floor = str(int(str(a.period_end)[:4]) - 1)
    others = sorted({(str(x.period_start), str(x.period_end), x.days())
                     for x in fs._cand(tag, "USD")
                     if x.period_start and str(x.period_end) < str(a.period_end)
                     and str(x.period_end) >= floor}, key=lambda t: t[1])
    return dict(annual=(str(a.period_start), str(a.period_end), a.days()),
                ytd=(str(y.period_start), str(y.period_end), y.days()),
                prior_year_durations=[(s, e, d) for s, e, d in others if 60 <= (d or 0) <= 300][:8])


def _revenue_ttm(fs):
    for tag in REV_TAGS:
        o, _, annual_only = _current_ttm(fs, tag)
        if o is not None:
            return o, annual_only
    return None, False


PERIOD_WINDOW_DAYS = 31      # a fiscal year "contains" a period end within this slack
ASSET_WINDOW_DAYS = 100      # nearest balance-sheet date for an assets scale


def _current_scale(fs):
    rev, _ = _revenue_ttm(fs)
    inst = [o for o in fs._cand(ASSETS, "USD") if not o.period_start]
    assets = max(inst, key=lambda o: o.period_end) if inst else None
    return {"revenue": rev.value if rev is not None else None,
            "assets": assets.value if assets is not None else None}


def scales_for(fs):
    """Company scale for basis materiality (Decision A, D6), as a dict:
    revenue / assets   CURRENT figures (TTM revenue, latest total assets). Kept for the
                       labelled fallback and for reporting; NOT period-matched.
    resolver           callable(tag, period_start, period_end) -> (value, basis, source),
                       the D6 period-matched lookup (see resolve_scale).
    It only sets a materiality threshold, never a factor value."""
    cur = _current_scale(fs)
    cur["resolver"] = lambda tag, ps, pe: resolve_scale(fs, tag, ps, pe, cur)
    return cur


def _near(pe_a, pe_b, days):
    return abs((_d(pe_a) - _d(pe_b)).days) <= days


def resolve_scale(fs, tag, period_start, period_end, current=None):
    """D6: materiality scale for the HISTORICAL period of the observation under test.

    Order (each step returns the LOWER of competing versions, so a disagreement can only
    make the guard stricter, never looser):
      1. annual revenue of the fiscal year containing the period, from a revenue tag OTHER
         than the one in dispute (a disputed revenue never sets its own threshold);
      2. total assets at the nearest balance-sheet date within 100 days (for an Assets key,
         a different date, never its own observation);
      3. the CURRENT scale, labelled CURRENT_FALLBACK;
      4. nothing: (None, NONE) and the caller uses the $100,000 floor.
    Only steps 1 and 2 are PERIOD_MATCHED."""
    cat = B.SCALE_CATEGORIES.get(tag)
    pe = str(period_end)[:10]
    pe_start = str(period_start)[:10] if period_start else None

    def annual_rev():
        vals = []
        for t in REV_TAGS:
            if t == tag:
                continue
            for pe_a, o in _annual(fs, t).items():
                if o.period_start and _d(o.period_start) - timedelta(days=PERIOD_WINDOW_DAYS) \
                        <= _d(pe) <= _d(pe_a) + timedelta(days=PERIOD_WINDOW_DAYS) and o.value > 0:
                    vals.append((abs((_d(pe_a) - _d(pe)).days), o.value, t, pe_a))
        if not vals:
            return None
        best = min(v[0] for v in vals)
        pick = [v for v in vals if v[0] == best]
        v = min(pick, key=lambda x: x[1])
        return v[1], f"annual {v[2]} FY ending {v[3]}"

    def assets_near():
        cands = []
        for o in fs._cand(ASSETS, "USD"):
            if o.period_start or o.value <= 0:
                continue
            if tag == ASSETS and o.period_end == pe:
                continue                      # never the disputed date itself
            if _near(o.period_end, pe, ASSET_WINDOW_DAYS):
                cands.append((abs((_d(o.period_end) - _d(pe)).days), o.value, o.period_end))
        if not cands:
            return None
        best = min(c[0] for c in cands)
        v = min((c for c in cands if c[0] == best), key=lambda x: x[1])
        return v[1], f"total assets at {v[2]}"

    if cat == "assets":
        order = (assets_near, annual_rev)
    else:
        order = (annual_rev, assets_near)
    for fn in order:
        got = fn()
        if got is not None:
            return got[0], B.SCALE_PERIOD_MATCHED, got[1]
    cur = current if current is not None else _current_scale(fs)
    if cat == "revenue":
        v = cur.get("revenue")
    elif cat == "assets":
        v = cur.get("assets")
    else:
        v = cur.get("revenue") or cur.get("assets")
    if v is not None:
        return v, B.SCALE_CURRENT_FALLBACK, "current scale applied to a historical period"
    return None, B.SCALE_NONE, "no scale available; $100,000 floor only"


def _scale_caveat(fs, reg, tags, assets_ends=()):
    """D10: reason list when a computable factor leans on a flagged key whose scale is not
    period-matched. Empty when there is no registry, no flagged leg, or the scale is verified."""
    if reg is None or len(reg) == 0:
        return []
    legs = []
    for tag in tags:
        o, _, parts = fs.ttm(tag)
        legs.extend(parts if parts else ([o] if o is not None else []))
    for pe in assets_ends:
        o = _instant_on(fs, ASSETS, pe)
        if o is not None:
            legs.append(o)
    return [B.REASON_SCALE_UNVERIFIED] if reg.scale_unverified(legs) else []


def _apply_caveat(state, reasons):
    """AVAILABLE -> PARTIAL; PARTIAL stays PARTIAL; UNKNOWN / NOT_APPLICABLE untouched.
    Never upgrades. The flag is added so the reason survives in the output."""
    if not reasons or state.state not in ("AVAILABLE", "PARTIAL"):
        return state
    state.state = "PARTIAL"
    for r in reasons:
        if r not in state.flags:
            state.flags.append(r)
        if r not in state.reasons:
            state.reasons.append(r)
    return state


def _aligned(*obs):
    """Same period and same filing."""
    return len({(o.period_end, o.accession) for o in obs}) == 1


def _instant_on(fs, tag, period_end):
    for o in fs._cand(tag, "USD"):
        if not o.period_start and o.period_end == period_end:
            return o
    return None


def _annual(fs, tag):
    """{period_end: obs} of full-year duration facts."""
    return {o.period_end: o for o in fs._cand(tag, "USD")
            if o.period_start and o.days() and ANNUAL[0] <= o.days() <= ANNUAL[1]}


def _annual_revenue(fs):
    """{period_end: (obs, tag)}; one concept per period, first present in REV_TAGS order."""
    out = {}
    for tag in REV_TAGS:
        for pe, o in _annual(fs, tag).items():
            out.setdefault(pe, (o, tag))
    return out


def _paired_status(reasons, flags, annual_only):
    if annual_only:
        reasons.append("current figure is annual-only")
    return "PARTIAL" if (reasons or flags) else "AVAILABLE"


# ---- basis dependency resolution (quality-v1.1) ---------------------------
def _basis_block(fs, reg, tags):
    """Reasons why a TTM-based calculation may not be computed. Per-leg, not per-company."""
    if reg is None or len(reg) == 0:
        return []
    legs = []
    for tag in tags:
        o, why, parts = fs.ttm(tag)
        legs.extend(parts if parts else ([o] if o is not None else []))
    out = []
    for o in legs:
        r = reg.blocking(o.tag, o.period_start, o.period_end, o.unit, o.filed_at)
        if r:
            out.append(r)
    if reg.crosses_boundary(legs):
        out.append(B.REASON_BOUNDARY)
    return sorted(set(out))


def _assets_basis(reg, got):
    if reg is None or len(reg) == 0:
        return []
    out = []
    for _, o in got:
        r = reg.blocking(o.tag, o.period_start, o.period_end, o.unit, o.filed_at)
        if r:
            out.append(B.REASON_ASSETS)
    if reg.crosses_boundary([o for _, o in got]):
        out.append(B.REASON_BOUNDARY)
    return sorted(set(out))


# ---- accrual quality ------------------------------------------------------
def accruals(fs, basis=None):
    ni, r1, a1 = _current_ttm(fs, NI)
    cfo, r2, a2 = _current_ttm(fs, OCF)
    if ni is None or cfo is None:
        return _unknown(r1 + r2 or ["net income or operating cash flow absent"])
    fy_ends = sorted(_annual(fs, NI))
    assets = {pe: _instant_on(fs, ASSETS, pe) for pe in fy_ends[-2:]}
    got = [(pe, o) for pe, o in assets.items() if o is not None and o.value > 0]
    ev = dict(ni=_src(ni), cfo=_src(cfo))
    if not got:
        return _unknown(["total assets absent at fiscal-year-ends"], **ev)
    blocked = _basis_block(fs, basis, [NI, OCF]) + _assets_basis(basis, got)
    if blocked:
        return _unknown(blocked, **ev)
    reasons, flags = [], []
    if not _aligned(ni, cfo):
        reasons.append("NI and CFO not the same period and filing")
    if len(got) == 1:
        flags.append("ENDING_ASSETS_ONLY")
        reasons.append("average assets needs two fiscal-year-ends; one available")
    avg = sum(o.value for _, o in got) / len(got)
    val = (ni.value - cfo.value) / avg
    ev.update(average_assets=_num(avg), assets_dates=[pe for pe, _ in got])
    if abs(val) > Decimal(str(ACCRUAL_IMPLAUSIBLE_ABS)):
        ev["raw_value"] = _num(val)
        return QState("UNKNOWN", None, raw_value=_num(val), calculation_valid=True,
                      flags=["IMPLAUSIBLE_MAGNITUDE"],
                      reasons=["accrual magnitude beyond +/-100% of average assets; "
                               "interpretation suppressed pending verification"],
                      evidence=ev)
    state = _paired_status(reasons, flags, a1 or a2)
    if val > Decimal(str(ACCRUAL_FLAG)):
        flags.append("HIGH_POSITIVE_ACCRUALS")
    elif val < Decimal(str(-ACCRUAL_FLAG)):
        flags.append("LARGE_NEGATIVE_ACCRUALS_REVIEW")
    return QState(state, _num(val), raw_value=_num(val), calculation_valid=True,
                  flags=flags, reasons=reasons, evidence=ev)


# ---- CFO / FCF conversion -------------------------------------------------
def _band_conversion(x):
    return "STRONG" if x > CONVERSION_STRONG else "ADEQUATE" if x >= CONVERSION_ADEQUATE else "WEAK"


def cash_conversion(fs, ticker=None, basis=None):
    if ticker in SPECIALIST_REIT_PENDING:
        na = lambda: QState("NOT_APPLICABLE", flags=["SPECIALIST_REIT_PENDING"],
                            reasons=["SPECIALIST_REIT_PENDING"])
        return {"cfo": na(), "fcf": na()}
    ni, r1, a1 = _current_ttm(fs, NI)
    cfo, r2, a2 = _current_ttm(fs, OCF)
    if ni is None or cfo is None:
        m = r1 + r2 or ["net income or operating cash flow absent"]
        return {"cfo": _unknown(m), "fcf": _unknown(m)}
    cap, cap_why, _ = _current_ttm(fs, CAPEX)
    rev, _ = _revenue_ttm(fs)
    reasons = []
    if not _aligned(ni, cfo):
        reasons.append("NI and CFO not the same period and filing")
    ev = dict(ni=_src(ni), cfo=_src(cfo), cfo_value=_num(cfo.value),
              ni_value=_num(ni.value), revenue_value=_num(rev.value) if rev else None)
    ni_blocked = _basis_block(fs, basis, [NI])
    nonpos = ni.value <= 0
    near = (not nonpos) and rev is not None and rev.value > 0 and \
        abs(ni.value) < rev.value * Decimal(str(NEAR_ZERO_FRACTION))
    suppressed = nonpos or near
    ev["suppression_cause"] = ("NI_NON_POSITIVE" if nonpos
                               else "NI_UNDER_1PCT_OF_REVENUE" if near else None)
    ev["suppression_threshold"] = (_num(rev.value * Decimal(str(NEAR_ZERO_FRACTION)))
                                   if rev else None)
    if rev is None and ni.value > 0:
        reasons.append("revenue absent: near-zero earnings test skipped")

    def build(numer, extra):
        e = dict(ev); e.update(extra)
        if suppressed:
            e["raw_numerator"] = _num(numer)
            e["raw_denominator"] = _num(ni.value)
            if rev is not None and rev.value:
                e["margin"] = _num(numer / rev.value)
            raw = _num(numer / ni.value) if ni.value != 0 else None
            return QState("PARTIAL", None, raw_value=raw, calculation_valid=raw is not None,
                          flags=["NEAR_ZERO_DENOMINATOR",
                                 "RATIO_SUPPRESSED_EARNINGS_NEGATIVE_OR_NEAR_ZERO"],
                          reasons=list(reasons), evidence=e)
        val = numer / ni.value
        rs = list(reasons)
        st = _paired_status(rs, [], a1 or a2)
        return QState(st, _num(val), raw_value=_num(val), calculation_valid=True,
                      band=_band_conversion(val), reasons=rs, evidence=e)

    out = {"cfo": _unknown(ni_blocked, **ev) if ni_blocked else build(cfo.value, {})}
    if cap is None:
        out["fcf"] = _unknown(cap_why or ["PaymentsToAcquirePropertyPlantAndEquipment absent"], cfo=_src(cfo))
    elif ni_blocked:
        out["fcf"] = _unknown(ni_blocked, **ev)
    else:
        fcf_v = cfo.value - cap.value
        f = build(fcf_v, dict(capex=_src(cap), fcf_value=fcf_v))
        if not _aligned(ni, cap):
            f.reasons.append("capex not the same period and filing")
            f.state = "PARTIAL"
        out["fcf"] = f
    return out


# ---- operating margin -----------------------------------------------------
def operating_margin(fs, asof_years=3, basis=None):
    ebit, r1, a1 = _current_ttm(fs, EBIT)
    rev, a2 = _revenue_ttm(fs)
    if ebit is None or rev is None or rev.value == 0:
        miss = r1 + ([] if rev else ["revenue absent or not current"]) + \
               (["revenue is zero"] if rev and rev.value == 0 else [])
        return {"current": _unknown(miss or ["operating income or revenue absent"]),
                "trend": _unknown(["current margin unavailable"])}
    blocked = _basis_block(fs, basis, [EBIT] + list(REV_TAGS))
    if blocked:
        return {"current": _unknown(blocked, ebit=_src(ebit), revenue=_src(rev)),
                "trend": _unknown(["current margin unavailable"])}
    reasons = []
    if not _aligned(ebit, rev):
        reasons.append("ratio legs not from same filing")
    cur_level = ebit.value / rev.value
    cur_flags = (["UNUSUAL_MARGIN_LEVEL"] if abs(cur_level) > Decimal(str(UNUSUAL_MARGIN_LEVEL_ABS)) else [])
    cur_state = _paired_status(reasons, list(cur_flags), a1 or a2)
    cur = QState(cur_state, _num(cur_level), raw_value=_num(cur_level), calculation_valid=True,
                 flags=cur_flags, reasons=reasons,
                 evidence=dict(ebit=_src(ebit), revenue=_src(rev)))
    ann_e, ann_r = _annual(fs, EBIT), _annual_revenue(fs)
    cut = _d(fs.asof) - timedelta(days=365 * asof_years + 30)
    pts = sorted(pe for pe in ann_e if pe in ann_r and _d(pe) >= cut
                 and ann_r[pe][0].value != 0)
    if len(pts) < MIN_DIRECTION_POINTS:
        return {"current": cur, "trend": QState(
            "UNKNOWN", reasons=[f"{len(pts)} aligned annual points; {MIN_DIRECTION_POINTS} needed"])}
    pts = pts[-MIN_DIRECTION_POINTS:] if len(pts) < MIN_DURABILITY_POINTS else pts[-MIN_DURABILITY_POINTS:]
    m = [ann_e[p].value / ann_r[p][0].value for p in pts]
    trend_pts = pts[-MIN_DIRECTION_POINTS:]
    first, last = m[-MIN_DIRECTION_POINTS], m[-1]
    bps = (last - first) * 10000
    base_ev = dict(periods=pts, margins=[_num(x) for x in m], level_prior=_num(first),
                   level_current=_num(last),
                   both_periods_negative=bool(first < 0 and last < 0))
    if abs(bps) > Decimal(str(MARGIN_TREND_IMPLAUSIBLE_BPS)):
        return {"current": cur, "trend": QState(
            "PARTIAL", None, raw_value=_num(bps), calculation_valid=True,
            flags=["IMPLAUSIBLE_TREND_MAGNITUDE"],
            reasons=["margin trend beyond +/-100,000 bps; magnitude suppressed, levels preserved"],
            evidence=dict(base_ev, raw_bps=_num(bps)))}
    band = ("IMPROVING" if bps >= MARGIN_STABLE_BPS
            else "DETERIORATING" if bps < -MARGIN_STABLE_BPS else "STABLE")
    flags, why = [], []
    if any(abs(x) > Decimal(str(UNUSUAL_MARGIN_LEVEL_ABS)) for x in (first, last)):
        flags.append("UNUSUAL_MARGIN_LEVEL")
    if len({ann_r[p][1] for p in trend_pts}) > 1:
        flags.append("REVENUE_CONCEPT_CHANGED")
        why.append("revenue concept changed between compared periods")
    if any(not _aligned(ann_e[p], ann_r[p][0]) for p in trend_pts):
        why.append("ratio legs not from same filing")
    steps = [m[i + 1] - m[i] for i in range(len(m) - 1)]
    state = "PARTIAL" if (flags or why) else "AVAILABLE"
    trend = QState(state, _num(bps), raw_value=_num(bps), calculation_valid=True,
                   band=band, flags=flags, reasons=why,
                   evidence=dict(base_ev, up_steps=sum(1 for s in steps if s > 0),
                                 steps=len(steps),
                                 durability_points=len(pts) >= MIN_DURABILITY_POINTS))
    return {"current": cur, "trend": trend}


# ---- SBC burden -----------------------------------------------------------
def sbc_burden(fs, ticker=None, basis=None):
    if ticker in SPECIALIST_REIT_PENDING:
        na = lambda: QState("NOT_APPLICABLE", flags=["SPECIALIST_REIT_PENDING"],
                            reasons=["SPECIALIST_REIT_PENDING"])
        return {"revenue": na(), "cfo": na()}
    sbc, r1, a1 = _current_ttm(fs, SBC)
    if sbc is None:
        u = _unknown(r1 or ["ShareBasedCompensation absent"])
        return {"revenue": u, "cfo": _unknown(r1 or ["ShareBasedCompensation absent"])}
    rev, a2 = _revenue_ttm(fs)
    cfo, r3, a3 = _current_ttm(fs, OCF)
    out = {}
    rev_blocked = _basis_block(fs, basis, list(REV_TAGS))
    if rev is None or rev.value <= 0:
        out["revenue"] = _unknown(["revenue absent, not current or not positive"], sbc=_src(sbc))
    elif rev_blocked:
        out["revenue"] = _unknown(rev_blocked, sbc=_src(sbc), revenue=_src(rev))
    else:
        rs = []
        if not _aligned(sbc, rev):
            rs.append("ratio legs not from same filing")
        v = sbc.value / rev.value
        band = ("HIGH" if v > Decimal(str(SBC_REV_HIGH))
                else "WATCH" if v > Decimal(str(SBC_REV_WATCH)) else "NONE")
        out["revenue"] = QState(_paired_status(rs, [], a1 or a2), _num(v),
                                raw_value=_num(v), calculation_valid=True, band=band,
                                reasons=rs, evidence=dict(sbc=_src(sbc), revenue=_src(rev)))
    if cfo is None:
        out["cfo"] = _unknown(r3 or ["operating cash flow absent"], sbc_value=_num(sbc.value))
    else:
        cfo_blocked = _basis_block(fs, basis, [SBC, OCF])
        near = rev is not None and rev.value > 0 and \
            abs(cfo.value) < rev.value * Decimal(str(NEAR_ZERO_FRACTION))
        below_floor = cfo.value < Decimal(str(CFO_MIN_MEANINGFUL_USD))
        suppressed = cfo.value <= 0 or near or below_floor
        ev = dict(sbc=_src(sbc), cfo=_src(cfo), sbc_value=_num(sbc.value),
                  cfo_value=_num(cfo.value), threshold_usd=CFO_MIN_MEANINGFUL_USD,
                  threshold_pct_of_revenue=_num(rev.value * Decimal(str(NEAR_ZERO_FRACTION)))
                  if rev else None)
        if cfo_blocked:
            out["cfo"] = _unknown(cfo_blocked, **ev)
        elif suppressed:
            flags = ["NEAR_ZERO_DENOMINATOR", "RATIO_SUPPRESSED_CFO_NOT_POSITIVE_OR_NEAR_ZERO"]
            rs = []
            if cfo.value > 0 and below_floor and not near:
                flags.append("CFO_BELOW_MEANINGFUL_FLOOR")
                rs.append("CFO below the $1M meaningfulness floor")
            raw = _num(sbc.value / cfo.value) if cfo.value != 0 else None
            ev.update(raw_numerator=_num(sbc.value), raw_denominator=_num(cfo.value))
            out["cfo"] = QState("PARTIAL", None, raw_value=raw, calculation_valid=raw is not None,
                                flags=flags, reasons=rs, evidence=ev)
        elif rev is None or rev.value <= 0:
            # near-zero test cannot be run without revenue: compute, but restricted
            v = sbc.value / cfo.value
            band = ("HIGH" if v > Decimal(str(SBC_CFO_HIGH))
                    else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE")
            out["cfo"] = QState("PARTIAL", _num(v), band=band,
                                reasons=["revenue absent: near-zero CFO test skipped"],
                                evidence=dict(sbc=_src(sbc), cfo=_src(cfo)))
        else:
            rs = []
            if not _aligned(sbc, cfo):
                rs.append("ratio legs not from same filing")
            v = sbc.value / cfo.value
            band = ("HIGH" if v > Decimal(str(SBC_CFO_HIGH))
                    else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE")
            out["cfo"] = QState(_paired_status(rs, [], a1 or a3), _num(v),
                                raw_value=_num(v), calculation_valid=True, band=band,
                                reasons=rs, evidence=dict(sbc=_src(sbc), cfo=_src(cfo)))
    return out


# ---- D5: two revenue definitions (client letter 19 Dec, quality-v1.2) ---------------------
REVENUE_REPORTED = "REPORTED_GAAP_REVENUE"        # PRIMARY: every ratio denominator uses this
REVENUE_COMMERCIAL = "COMMERCIAL_REVENUE"          # SUPPLEMENTARY: reported less non-commercial income
REASON_NOT_SEPARABLE = "COMMERCIAL_REVENUE_NOT_SEPARABLE"

# Verified, per-company separation of non-commercial revenue (grants, collaboration funding...).
# cik -> dict(component_tags=[us-gaap/extension tags], evidence="...", verified="YYYY-MM-DD").
# EMPTY ON PURPOSE: a component is never inferred from a tag name or a revenue jump. Until a
# separation is verified against a filing, commercial revenue is UNKNOWN. Note the stored fact
# set carries only the quality tags, so component tags must also be added to the backfill scope.
COMMERCIAL_SEPARATIONS: dict = {}


def revenue_definitions(fs, cik=None, separations=None):
    """{'reported': QState, 'commercial': QState}. Reported GAAP revenue is the primary
    definition. Commercial revenue is reported revenue less verified non-commercial components;
    where they cannot be separated it is UNKNOWN, never a guess and never equal to reported."""
    seps = COMMERCIAL_SEPARATIONS if separations is None else separations
    rev, annual_only = _revenue_ttm(fs)
    if rev is None:
        u = lambda: QState("UNKNOWN", reasons=["revenue absent or not current"])
        return {"reported": u(), "commercial": u()}
    flags = ["ANNUAL_ONLY"] if annual_only else []
    rep = QState("PARTIAL" if annual_only else "AVAILABLE", _num(rev.value),
                 raw_value=_num(rev.value), calculation_valid=True, flags=list(flags),
                 reasons=["current figure is annual-only"] if annual_only else [],
                 evidence=dict(definition=REVENUE_REPORTED, source=_src(rev), tag=rev.tag))
    sep = seps.get(str(cik)) if cik is not None else None
    if not sep:
        return {"reported": rep, "commercial": QState(
            "UNKNOWN", flags=[REASON_NOT_SEPARABLE], reasons=[REASON_NOT_SEPARABLE],
            evidence=dict(definition=REVENUE_COMMERCIAL, reported=_num(rev.value),
                          note="no verified separation of non-commercial revenue on record"))}
    parts, missing = [], []
    for t in sep["component_tags"]:
        o, _, a = _current_ttm(fs, t)
        (parts if o is not None else missing).append((t, o))
    if missing:
        return {"reported": rep, "commercial": QState(
            "UNKNOWN", flags=[REASON_NOT_SEPARABLE],
            reasons=[REASON_NOT_SEPARABLE, "component absent: " + ",".join(t for t, _ in missing)],
            evidence=dict(definition=REVENUE_COMMERCIAL, reported=_num(rev.value)))}
    comp = sum((o.value for _, o in parts), Decimal(0))
    val = rev.value - comp
    ev = dict(definition=REVENUE_COMMERCIAL, reported=_num(rev.value), non_commercial=_num(comp),
              components=[dict(tag=t, value=_num(o.value), source=_src(o)) for t, o in parts],
              separation_evidence=sep.get("evidence"), separation_verified=sep.get("verified"))
    if val < 0 or comp < 0:
        return {"reported": rep, "commercial": QState(
            "UNKNOWN", reasons=["components exceed reported revenue or are negative"], evidence=ev)}
    st = "PARTIAL" if (annual_only or any(a for _, _, a in
                                          [(t, o, _current_ttm(fs, t)[2]) for t, o in parts])) else "AVAILABLE"
    return {"reported": rep, "commercial": QState(
        st, _num(val), raw_value=_num(val), calculation_valid=True, evidence=ev)}


def grant_dependence(rd):
    """D5: material grant dependence, flagged for later business-quality analysis. DORMANT until
    component data exists: NOT_ASSESSED when revenue cannot be separated. When it can, the
    non-commercial share is reported but NO flag is raised, because the client has not approved
    a materiality threshold for it (threshold None, flagged None; never guessed)."""
    c = rd["commercial"]
    if c.state not in ("AVAILABLE", "PARTIAL"):
        return dict(status="NOT_ASSESSED", reason=REASON_NOT_SEPARABLE, non_commercial_share=None,
                    threshold=None, flagged=None)
    ev = c.evidence
    rep = ev["reported"]
    share = (ev["non_commercial"] / rep) if rep else None
    return dict(status="MEASURED", reason=None, non_commercial_share=share,
                threshold=None, flagged=None,
                note="no approved threshold: share reported, flag not raised")


def evaluate_tier1(fs, ticker=None, basis=None, cik=None):
    """All Tier 1 factors for one company as plain dicts (JSON-serialisable)."""
    if ticker in SPECIALIST_REIT_PENDING:
        na = lambda: QState("NOT_APPLICABLE", flags=["SPECIALIST_REIT_PENDING"],
                            reasons=["SPECIALIST_REIT_PENDING"]).to_dict()
        return {"formula_version": FORMULA_VERSION, "asof": fs.asof,
                "specialist_status": "SPECIALIST_REIT_PENDING",
                "evidence_coverage": None,
                "basis_discontinuities": len(basis) if basis is not None else 0,
                **{k: na() for k in TIER1_KEYS}}
    cc = cash_conversion(fs, ticker, basis)
    om = operating_margin(fs, basis=basis)
    sb = sbc_burden(fs, ticker, basis)
    ac = accruals(fs, basis)
    # D10: a computable factor that leans on a flagged key with an unverified materiality scale
    # is PARTIAL / MATERIALITY_SCALE_UNVERIFIED. Factors the basis guard already blocked stay
    # UNKNOWN / TTM_BASIS_MAY_DIFFER (the caveat never touches UNKNOWN).
    fy_ends = sorted(_annual(fs, NI))[-2:]
    cav = lambda tags, ends=(): _scale_caveat(fs, basis, tags, ends)
    _apply_caveat(ac, cav([NI, OCF], fy_ends))
    _apply_caveat(cc["cfo"], cav([NI, OCF]))
    _apply_caveat(cc["fcf"], cav([NI, OCF, CAPEX]))
    _apply_caveat(om["current"], cav([EBIT] + list(REV_TAGS)))
    _apply_caveat(om["trend"], cav([EBIT] + list(REV_TAGS)))
    _apply_caveat(sb["revenue"], cav([SBC] + list(REV_TAGS)))
    _apply_caveat(sb["cfo"], cav([SBC, OCF]))
    out = {"formula_version": FORMULA_VERSION, "asof": fs.asof, "specialist_status": None,
           "basis_discontinuities": len(basis) if basis is not None else 0,
           "accruals": ac.to_dict(),
           "cfo_conversion": cc["cfo"].to_dict(), "fcf_conversion": cc["fcf"].to_dict(),
           "operating_margin_current": om["current"].to_dict(),
           "operating_margin_trend": om["trend"].to_dict(),
           "sbc_revenue": sb["revenue"].to_dict(), "sbc_cfo": sb["cfo"].to_dict()}
    rd = revenue_definitions(fs, cik)
    out["revenue_denominator"] = REVENUE_REPORTED       # every ratio above uses reported GAAP revenue
    out["revenue_reported"] = rd["reported"].to_dict()
    out["revenue_commercial"] = rd["commercial"].to_dict()
    out["grant_dependence"] = grant_dependence(rd)
    states = [out[k]["state"] for k in TIER1_KEYS]
    applicable = [s for s in states if s != "NOT_APPLICABLE"]
    score = sum(1.0 if s == "AVAILABLE" else 0.5 if s == "PARTIAL" else 0.0
                for s in applicable)
    out["evidence_coverage"] = round(score / len(applicable), 2) if applicable else None
    return out