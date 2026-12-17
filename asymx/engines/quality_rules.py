"""Quality Engine — policy quality-v1.0 (frozen 2026-12-16), Tier 1 factors.

Per company and factor the engine answers with one of four states and never a
score: AVAILABLE, PARTIAL, UNKNOWN, NOT_APPLICABLE. A missing input is never zero.
PARTIAL is a restricted computation and is never upgraded. Everything is read
point-in-time through survival_rules.FactSet (latest filing wins, later filings
invisible, dimensioned and impossible-future rows ignored).

Client decisions embedded (16 Dec 2026 review of the Step 3B proposal):
  * Accruals: (NI - CFO) / average total assets over two fiscal-year-ends.
    > +10%  -> HIGH_POSITIVE_ACCRUALS; < -10% -> LARGE_NEGATIVE_ACCRUALS_REVIEW,
    a REVIEW flag, not a penalty. The two directions are never penalised alike.
  * CFO and FCF conversion are separate results, never blended. Ratio suppressed
    when NI <= 0 or |NI| < 1% of revenue (absolute CFO / FCF / margins reported,
    state PARTIAL). Capex absent -> FCF UNKNOWN, CFO conversion still computes.
  * Operating margin: same filing and period for both legs, else PARTIAL.
    Direction over 3 years needs >= 3 aligned annual points (5 for durability).
    A revenue-concept change between compared points -> REVENUE_CONCEPT_CHANGED, PARTIAL.
  * SBC burden: SBC/revenue and SBC/CFO separate. SBC/CFO is suppressed when CFO <= 0
    or near zero (< 1% of revenue); SBC/revenue stays available on its own.
    Share dilution is NOT computed here (it belongs to Survival).
  * Confirmed REITs are routed to SPECIALIST_REIT_PENDING and get no industrial
    cash-conversion result. Name keywords alone never confirm a REIT.
  * Pre-revenue companies are UNKNOWN with reason NOT_MEANINGFUL_PRE_REVENUE,
    never NOT_APPLICABLE.
NOT YET BUILT in this module (specified below as frozen constants for Tier 2/3):
invested capital (two cash versions), ROIC with tax sensitivities, incremental
factors, capital efficiency, gross margin, quarter-over-quarter margin comparison
(Q3 vs Q3) and TTM-vs-prior-TTM. The foreign-tax flag cannot be built: no
foreign-income or foreign-tax tag is held. The operating-side invested-capital
reconciliation needs total liabilities, which is not ingested, so it would be UNKNOWN.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from asymx.engines.survival_rules import FactSet, _d, _num, ANNUAL

FORMULA_VERSION = "quality-v1.0"
STATES = ("AVAILABLE", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE")

# ---- tags ---------------------------------------------------------------
REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")
NI = "NetIncomeLoss"
OCF = "NetCashProvidedByUsedInOperatingActivities"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
EBIT = "OperatingIncomeLoss"
SBC = "ShareBasedCompensation"
ASSETS = "Assets"

# ---- frozen thresholds (quality-v1.0, research-policy parameters) --------
CURRENT_MAX_AGE_DAYS = 200          # a "current" figure must end within this of the as-of date
ACCRUAL_FLAG = 0.10
NEAR_ZERO_FRACTION = 0.01           # |NI| or CFO below 1% of revenue is near zero
CONVERSION_STRONG, CONVERSION_ADEQUATE = 1.0, 0.7
MARGIN_STABLE_BPS = 200
MIN_DIRECTION_POINTS, MIN_DURABILITY_POINTS = 3, 5
SBC_REV_WATCH, SBC_REV_HIGH = 0.10, 0.20
SBC_CFO_WATCH, SBC_CFO_HIGH = 0.20, 0.50
# Frozen for Tier 2/3 (not yet used):
OPERATING_CASH_FLOOR_PCT_REVENUE = 0.02       # reference version B; version A subtracts all cash
STATUTORY_TAX_SENSITIVITIES = (0.15, 0.21, 0.30)
EFFECTIVE_TAX_RANGE = (0.0, 0.40)
INCREMENTAL_MIN_POINTS = 4
INCREMENTAL_DELTA_IC_FLOOR_PCT, INCREMENTAL_DELTA_IC_FLOOR_USD = 0.05, 10_000_000
LARGE_IC_CHANGE_PCT = 0.50                    # flag LARGE_INVESTED_CAPITAL_CHANGE, factor PARTIAL
ROIC_BANDS = (0.15, 0.08)

# Confirmed REITs only (SEC filing / tax-status evidence). INVH, TRNO, GTY are candidates
# awaiting confirmation and are deliberately NOT in the routing set.
# Confirmed from each issuer's own 10-K tax-status text (17 Dec 2026):
#   INVH "We have elected to qualify as a REIT" (10-K FY2025, REIT Qualification)
#   TRNO "We elected to be taxed as a REIT ... taxable year ended 31 Dec 2010"
#   GTY  "we elected to be treated as a REIT ... beginning January 1, 2001"
# Routed by filing-based confirmation, never by name keywords.
SPECIALIST_REIT_PENDING: frozenset = frozenset({"INVH", "TRNO", "GTY"})
REIT_CANDIDATES_UNCONFIRMED = ()


@dataclass
class QState:
    state: str
    value: float | None = None
    band: str = "NONE"
    flags: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)

    def to_dict(self):
        ev = {k: (_num(v) if isinstance(v, Decimal) else v) for k, v in self.evidence.items()}
        return dict(state=self.state, value=_num(self.value), band=self.band,
                    flags=list(self.flags), reasons=list(self.reasons), evidence=ev)


def _unknown(reasons, **ev):
    return QState("UNKNOWN", reasons=list(reasons), evidence=dict(ev))


def _src(o):
    return dict(accession=o.accession, filed_at=o.filed_at, period_end=o.period_end)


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
    others = sorted({(str(x.period_start), str(x.period_end), x.days()) for x in fs._cand(tag, "USD")
                     if x.period_start and str(x.period_end) < str(a.period_end) and str(x.period_end) >= floor},
                    key=lambda t: t[1])
    return dict(annual=(str(a.period_start), str(a.period_end), a.days()),
                ytd=(str(y.period_start), str(y.period_end), y.days()),
                prior_year_durations=[(s, e, d) for s, e, d in others if 60 <= (d or 0) <= 300][:8])


def _revenue_ttm(fs):
    for tag in REV_TAGS:
        o, _, annual_only = _current_ttm(fs, tag)
        if o is not None:
            return o, annual_only
    return None, False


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


# ---- accrual quality ------------------------------------------------------
def accruals(fs):
    ni, r1, a1 = _current_ttm(fs, NI)
    cfo, r2, a2 = _current_ttm(fs, OCF)
    miss = r1 + r2
    if ni is None or cfo is None:
        return _unknown(miss or ["net income or operating cash flow absent"])
    fy_ends = sorted(_annual(fs, NI))
    assets = {pe: _instant_on(fs, ASSETS, pe) for pe in fy_ends[-2:]}
    got = [(pe, o) for pe, o in assets.items() if o is not None and o.value > 0]
    if not got:
        return _unknown(["total assets absent at fiscal-year-ends"], ni=_src(ni), cfo=_src(cfo))
    reasons, flags = [], []
    if not _aligned(ni, cfo):
        reasons.append("NI and CFO not the same period and filing")
    if len(got) == 1:
        flags.append("ENDING_ASSETS_ONLY")
        reasons.append("average assets needs two fiscal-year-ends; one available")
    avg = sum(o.value for _, o in got) / len(got)
    val = (ni.value - cfo.value) / avg
    state = _paired_status(reasons, flags, a1 or a2)
    if val > Decimal(str(ACCRUAL_FLAG)):
        flags.append("HIGH_POSITIVE_ACCRUALS")
    elif val < Decimal(str(-ACCRUAL_FLAG)):
        flags.append("LARGE_NEGATIVE_ACCRUALS_REVIEW")
    return QState(state, _num(val), flags=flags, reasons=reasons,
                  evidence=dict(ni=_src(ni), cfo=_src(cfo), average_assets=avg,
                                assets_dates=[pe for pe, _ in got]))


# ---- CFO / FCF conversion -------------------------------------------------
def _band_conversion(x):
    return "STRONG" if x > CONVERSION_STRONG else "ADEQUATE" if x >= CONVERSION_ADEQUATE else "WEAK"


def cash_conversion(fs, ticker=None):
    if ticker and ticker in SPECIALIST_REIT_PENDING:
        u = _unknown(["SPECIALIST_REIT_PENDING"])
        return {"cfo": u, "fcf": u}
    ni, r1, a1 = _current_ttm(fs, NI)
    cfo, r2, a2 = _current_ttm(fs, OCF)
    if ni is None or cfo is None:
        u = _unknown(r1 + r2 or ["net income or operating cash flow absent"])
        return {"cfo": u, "fcf": u}
    cap, cap_why, _ = _current_ttm(fs, CAPEX)
    rev, _ = _revenue_ttm(fs)
    reasons = []
    if not _aligned(ni, cfo):
        reasons.append("NI and CFO not the same period and filing")
    ev = dict(ni=_src(ni), cfo=_src(cfo), cfo_value=cfo.value, ni_value=ni.value,
              revenue_value=rev.value if rev else None)
    nonpos = ni.value <= 0
    near = (not nonpos) and rev is not None and abs(ni.value) < rev.value * Decimal(str(NEAR_ZERO_FRACTION))
    suppressed = nonpos or near
    # rule-mandated (NI <= 0) vs resting on the provisional 1%-of-revenue parameter
    ev["suppression_cause"] = "NI_NON_POSITIVE" if nonpos else "NI_UNDER_1PCT_OF_REVENUE" if near else None
    if rev is None and ni.value > 0:
        reasons.append("revenue absent: near-zero earnings test skipped")

    def build(numer, key, extra_ev):
        e = dict(ev, **extra_ev)
        if suppressed:
            if rev is not None and rev.value:
                e["margin"] = numer / rev.value
            return QState("PARTIAL", None, flags=["RATIO_SUPPRESSED_EARNINGS_NEGATIVE_OR_NEAR_ZERO"],
                          reasons=list(reasons), evidence=e)
        val = numer / ni.value
        rs = list(reasons)
        st = _paired_status(rs, [], a1 or a2)
        return QState(st, _num(val), band=_band_conversion(val), reasons=rs, evidence=e)

    out = {"cfo": build(cfo.value, "cfo", {})}
    if cap is None:
        out["fcf"] = _unknown(cap_why or ["PaymentsToAcquirePropertyPlantAndEquipment absent"], cfo=_src(cfo))
    else:
        fcf_v = cfo.value - cap.value
        out["fcf"] = build(fcf_v, "fcf", dict(capex=_src(cap), fcf_value=fcf_v))
        if not _aligned(ni, cap):
            out["fcf"].reasons.append("capex not the same period and filing")
            out["fcf"].state = "PARTIAL"
    return out


# ---- operating margin -----------------------------------------------------
def operating_margin(fs, asof_years=3):
    ebit, r1, a1 = _current_ttm(fs, EBIT)
    rev, a2 = _revenue_ttm(fs)
    if ebit is None or rev is None or rev.value == 0:
        miss = r1 + ([] if rev else ["revenue absent or not current"]) + (["revenue is zero"] if rev and rev.value == 0 else [])
        return {"current": _unknown(miss or ["operating income or revenue absent"]),
                "trend": _unknown(["current margin unavailable"])}
    reasons = []
    if not _aligned(ebit, rev):
        reasons.append("ratio legs not from same filing")
    cur_state = _paired_status(reasons, [], a1 or a2)
    cur = QState(cur_state, _num(ebit.value / rev.value), reasons=reasons,
                 evidence=dict(ebit=_src(ebit), revenue=_src(rev)))

    ann_e, ann_r = _annual(fs, EBIT), _annual_revenue(fs)
    cut = _d(fs.asof) - timedelta(days=365 * asof_years + 30)
    pts = sorted(pe for pe in ann_e if pe in ann_r and _d(pe) >= cut and ann_r[pe][0].value != 0)
    if len(pts) < MIN_DIRECTION_POINTS:
        return {"current": cur, "trend": QState(
            "UNKNOWN", reasons=[f"{len(pts)} aligned annual points; {MIN_DIRECTION_POINTS} needed"])}
    pts = pts[-MIN_DIRECTION_POINTS:] if len(pts) < MIN_DURABILITY_POINTS else pts[-MIN_DURABILITY_POINTS:]
    m = [ann_e[p].value / ann_r[p][0].value for p in pts]
    trend_pts = pts[-MIN_DIRECTION_POINTS:]
    first, last = m[-MIN_DIRECTION_POINTS], m[-1]
    bps = (last - first) * 10000
    band = "IMPROVING" if bps >= MARGIN_STABLE_BPS else "DETERIORATING" if bps < -MARGIN_STABLE_BPS else "STABLE"
    flags, why = [], []
    if len({ann_r[p][1] for p in trend_pts}) > 1:
        flags.append("REVENUE_CONCEPT_CHANGED")
        why.append("revenue concept changed between compared periods")
    if any(not _aligned(ann_e[p], ann_r[p][0]) for p in trend_pts):
        why.append("ratio legs not from same filing")
    steps = [m[i + 1] - m[i] for i in range(len(m) - 1)]
    state = "PARTIAL" if (flags or why) else "AVAILABLE"
    trend = QState(state, _num(Decimal(bps)), band=band, flags=flags, reasons=why,
                   evidence=dict(periods=pts, margins=[_num(x) for x in m],
                                 level_prior=_num(first), level_current=_num(last),
                                 both_periods_negative=bool(first < 0 and last < 0),
                                 up_steps=sum(1 for s in steps if s > 0), steps=len(steps),
                                 durability_points=len(pts) >= MIN_DURABILITY_POINTS))
    return {"current": cur, "trend": trend}


# ---- SBC burden -----------------------------------------------------------
def sbc_burden(fs):
    sbc, r1, a1 = _current_ttm(fs, SBC)
    if sbc is None:
        u = _unknown(r1 or ["ShareBasedCompensation absent"])
        return {"revenue": u, "cfo": u}
    rev, a2 = _revenue_ttm(fs)
    cfo, r3, a3 = _current_ttm(fs, OCF)
    out = {}
    if rev is None or rev.value <= 0:
        out["revenue"] = _unknown(["revenue absent, not current or not positive"], sbc=_src(sbc))
    else:
        rs = []
        if not _aligned(sbc, rev):
            rs.append("ratio legs not from same filing")
        v = sbc.value / rev.value
        band = "HIGH" if v > Decimal(str(SBC_REV_HIGH)) else "WATCH" if v > Decimal(str(SBC_REV_WATCH)) else "NONE"
        out["revenue"] = QState(_paired_status(rs, [], a1 or a2), _num(v), band=band, reasons=rs,
                                evidence=dict(sbc=_src(sbc), revenue=_src(rev)))
    if cfo is None:
        out["cfo"] = _unknown(r3 or ["operating cash flow absent"], sbc_value=sbc.value)
    else:
        near = rev is not None and rev.value > 0 and cfo.value < rev.value * Decimal(str(NEAR_ZERO_FRACTION))
        if cfo.value > 0 and not near and (rev is None or rev.value <= 0):
            # near-zero test cannot be run without revenue: compute, but restricted
            v = sbc.value / cfo.value
            band = "HIGH" if v > Decimal(str(SBC_CFO_HIGH)) else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE"
            out["cfo"] = QState("PARTIAL", _num(v), band=band,
                                reasons=["revenue absent: near-zero CFO test skipped"],
                                evidence=dict(sbc=_src(sbc), cfo=_src(cfo)))
        elif cfo.value <= 0 or near:
            out["cfo"] = QState("PARTIAL", None, flags=["RATIO_SUPPRESSED_CFO_NOT_POSITIVE_OR_NEAR_ZERO"],
                                evidence=dict(sbc_value=sbc.value, cfo_value=cfo.value, sbc=_src(sbc)))
        else:
            rs = []
            if not _aligned(sbc, cfo):
                rs.append("ratio legs not from same filing")
            v = sbc.value / cfo.value
            band = "HIGH" if v > Decimal(str(SBC_CFO_HIGH)) else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE"
            out["cfo"] = QState(_paired_status(rs, [], a1 or a3), _num(v), band=band, reasons=rs,
                                evidence=dict(sbc=_src(sbc), cfo=_src(cfo)))
    return out


def evaluate_tier1(fs, ticker=None):
    """All Tier 1 factors for one company as plain dicts (JSON-serialisable)."""
    cc = cash_conversion(fs, ticker)
    om = operating_margin(fs)
    sb = sbc_burden(fs)
    return {"formula_version": FORMULA_VERSION, "asof": fs.asof,
            "accruals": accruals(fs).to_dict(),
            "cfo_conversion": cc["cfo"].to_dict(), "fcf_conversion": cc["fcf"].to_dict(),
            "operating_margin_current": om["current"].to_dict(),
            "operating_margin_trend": om["trend"].to_dict(),
            "sbc_revenue": sb["revenue"].to_dict(), "sbc_cfo": sb["cfo"].to_dict()}
