"""Quality Engine — policy quality-v1.0, Tier 1 factors.
Frozen 2026-12-17 per client Step 3B final decisions. Band and flag thresholds
carry status PROVISIONAL_UNVALIDATED: research conventions, not calibrated
probabilities. They may not be retrospectively adjusted because particular
companies receive undesirable classifications; any change needs a new policy
version, documented justification, regression tests and before/after sensitivity.

Three concepts are kept separate in every result:
  raw_value          the arithmetic outcome, preserved even when suppressed
  calculation_valid  the arithmetic ran on present, aligned, in-window inputs
  state              the interpretation status (AVAILABLE/PARTIAL/UNKNOWN/NOT_APPLICABLE)
A mathematically computable number is never by itself an economic conclusion.

Client decisions embedded (17 Dec 2026):
  Accruals |value| > 100% of average assets -> UNKNOWN / IMPLAUSIBLE_MAGNITUDE,
    raw value and sources preserved, interpretation suppressed pending review.
  Margin-trend change beyond +/-100,000 bps -> magnitude suppressed, levels
    preserved, flag IMPLAUSIBLE_TREND_MAGNITUDE, no improving classification.
    Unusual margin levels (|level| > 100%) flagged UNUSUAL_MARGIN_LEVEL for review.
  Near-zero denominators: ratio suppressed when NI <= 0 or |NI| < 1% of revenue
    (conversion), and when CFO <= 0, |CFO| < 1% of revenue, or CFO < $1M
    (SBC/CFO). Suppressed means PARTIAL + NEAR_ZERO_DENOMINATOR with raw
    numerator, raw denominator, threshold and source accession; never zero.
  Invested capital: ratios require IC > $10M (ic_classification_gate).
  IC reconciliation: |IC_op - IC_fin| / |IC_fin| > 20% -> warning; operating side
    unavailable -> RECONCILIATION_UNAVAILABLE, never a pass.
  Confirmed REITs (filing/tax-status evidence only, never name keywords) are
  routed to SPECIALIST_REIT_PENDING: all seven Tier 1 factors NOT_APPLICABLE,
  evidence coverage not comparable, excluded from the industrial population.
Missing inputs remain UNKNOWN. PARTIAL is never upgraded. No composite score.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from asymx.engines.survival_rules import FactSet, _d, _num, ANNUAL

FORMULA_VERSION = "quality-v1.0"
POLICY_FROZEN_AT = "2026-12-17"
THRESHOLD_STATUS = "PROVISIONAL_UNVALIDATED"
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

# ---- thresholds (PROVISIONAL_UNVALIDATED unless noted) ------------------
CURRENT_MAX_AGE_DAYS = 200
ACCRUAL_FLAG = 0.10                     # directional rule approved; values provisional
ACCRUAL_IMPLAUSIBLE_ABS = 1.0           # approved guard
NEAR_ZERO_FRACTION = 0.01               # approved 1% of revenue
CONVERSION_STRONG, CONVERSION_ADEQUATE = 1.0, 0.7
MARGIN_STABLE_BPS = 200
MARGIN_TREND_IMPLAUSIBLE_BPS = 100_000  # approved guard
UNUSUAL_MARGIN_LEVEL_ABS = 1.0          # review flag, provisional
MIN_DIRECTION_POINTS, MIN_DURABILITY_POINTS = 3, 5
SBC_REV_WATCH, SBC_REV_HIGH = 0.10, 0.20
SBC_CFO_WATCH, SBC_CFO_HIGH = 0.20, 0.50
CFO_MIN_MEANINGFUL_USD = 1_000_000      # approved absolute floor
IC_MIN_MEANINGFUL_USD = 10_000_000      # approved de-minimis
IC_RECONCILIATION_MATERIALITY = 0.20    # approved tolerance

# ---- frozen for Tier 2/3 (not yet used) ---------------------------------
OPERATING_CASH_FLOOR_PCT_REVENUE = 0.02
STATUTORY_TAX_SENSITIVITIES = (0.15, 0.21, 0.30)
EFFECTIVE_TAX_RANGE = (0.0, 0.40)
INCREMENTAL_MIN_POINTS = 4
INCREMENTAL_DELTA_IC_FLOOR_PCT, INCREMENTAL_DELTA_IC_FLOOR_USD = 0.05, 10_000_000
LARGE_IC_CHANGE_PCT = 0.50
ROIC_BANDS = (0.15, 0.08)

# Confirmed from each issuer's own 10-K tax-status text (17 Dec 2026).
# Name keywords are investigation signals only, never confirmation.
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
    """A policy-version change must never silently alter stored results."""
    va, vb = a.get("policy_version"), b.get("policy_version")
    if va != vb:
        raise ValueError(f"policy version mismatch: {va} vs {vb}")
    return True


# ---- invested-capital gates (Tier 2/3 helpers, frozen now) ---------------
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
    o, why, parts = fs.ttm(tag)
    if o is None:
        return None, [f"{tag}: {why}"], False
    if fs.age(o) > CURRENT_MAX_AGE_DAYS:
        return None, [f"{tag}: latest period ended {o.period_end}, older than "
                      f"{CURRENT_MAX_AGE_DAYS} days"], False
    return o, [], len(parts) == 1


def ttm_diagnosis(fs, tag):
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


def _aligned(*obs):
    return len({(o.period_end, o.accession) for o in obs}) == 1


def _instant_on(fs, tag, period_end):
    for o in fs._cand(tag, "USD"):
        if not o.period_start and o.period_end == period_end:
            return o
    return None


def _annual(fs, tag):
    return {o.period_end: o for o in fs._cand(tag, "USD")
            if o.period_start and o.days() and ANNUAL[0] <= o.days() <= ANNUAL[1]}


def _annual_revenue(fs):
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
    ev = dict(ni=_src(ni), cfo=_src(cfo))
    if not got:
        return _unknown(["total assets absent at fiscal-year-ends"], **ev)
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


def cash_conversion(fs, ticker=None):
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

    out = {"cfo": build(cfo.value, {})}
    if cap is None:
        out["fcf"] = _unknown(cap_why or ["PaymentsToAcquirePropertyPlantAndEquipment absent"],
                              cfo=_src(cfo))
    else:
        fcf_v = cfo.value - cap.value
        f = build(fcf_v, dict(capex=_src(cap), fcf_value=_num(fcf_v)))
        if not _aligned(ni, cap):
            f.reasons.append("capex not the same period and filing")
            f.state = "PARTIAL"
        out["fcf"] = f
    return out


# ---- operating margin -----------------------------------------------------
def operating_margin(fs, asof_years=3):
    ebit, r1, a1 = _current_ttm(fs, EBIT)
    rev, a2 = _revenue_ttm(fs)
    if ebit is None or rev is None or rev.value == 0:
        miss = r1 + ([] if rev else ["revenue absent or not current"]) + \
               (["revenue is zero"] if rev and rev.value == 0 else [])
        return {"current": _unknown(miss or ["operating income or revenue absent"]),
                "trend": _unknown(["current margin unavailable"])}
    reasons = []
    if not _aligned(ebit, rev):
        reasons.append("ratio legs not from same filing")
    cur_level = ebit.value / rev.value
    cur_flags = (["UNUSUAL_MARGIN_LEVEL"] if abs(cur_level) > Decimal(str(UNUSUAL_MARGIN_LEVEL_ABS))
                 else [])
    cur = QState(_paired_status(reasons, list(cur_flags), a1 or a2), _num(cur_level),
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
def sbc_burden(fs, ticker=None):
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
    if rev is None or rev.value <= 0:
        out["revenue"] = _unknown(["revenue absent, not current or not positive"], sbc=_src(sbc))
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
        near = rev is not None and rev.value > 0 and \
            abs(cfo.value) < rev.value * Decimal(str(NEAR_ZERO_FRACTION))
        below_floor = cfo.value < Decimal(str(CFO_MIN_MEANINGFUL_USD))
        suppressed = cfo.value <= 0 or near or below_floor
        ev = dict(sbc=_src(sbc), cfo=_src(cfo), sbc_value=_num(sbc.value),
                  cfo_value=_num(cfo.value),
                  threshold_usd=CFO_MIN_MEANINGFUL_USD,
                  threshold_pct_of_revenue=_num(rev.value * Decimal(str(NEAR_ZERO_FRACTION)))
                  if rev else None)
        if suppressed:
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
            v = sbc.value / cfo.value
            band = ("HIGH" if v > Decimal(str(SBC_CFO_HIGH))
                    else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE")
            out["cfo"] = QState("PARTIAL", _num(v), raw_value=_num(v), calculation_valid=True,
                                band=band, reasons=["revenue absent: near-zero CFO test skipped"],
                                evidence=ev)
        else:
            rs = []
            if not _aligned(sbc, cfo):
                rs.append("ratio legs not from same filing")
            v = sbc.value / cfo.value
            band = ("HIGH" if v > Decimal(str(SBC_CFO_HIGH))
                    else "WATCH" if v > Decimal(str(SBC_CFO_WATCH)) else "NONE")
            out["cfo"] = QState(_paired_status(rs, [], a1 or a3), _num(v),
                                raw_value=_num(v), calculation_valid=True, band=band,
                                reasons=rs, evidence=ev)
    return out


def evaluate_tier1(fs, ticker=None):
    """All Tier 1 factors for one company as plain dicts (JSON-serialisable)."""
    if ticker in SPECIALIST_REIT_PENDING:
        na = lambda: QState("NOT_APPLICABLE", flags=["SPECIALIST_REIT_PENDING"],
                            reasons=["SPECIALIST_REIT_PENDING"]).to_dict()
        return {"formula_version": FORMULA_VERSION, "asof": fs.asof,
                "specialist_status": "SPECIALIST_REIT_PENDING",
                "evidence_coverage": None,
                "accruals": na(), "cfo_conversion": na(), "fcf_conversion": na(),
                "operating_margin_current": na(), "operating_margin_trend": na(),
                "sbc_revenue": na(), "sbc_cfo": na()}
    cc = cash_conversion(fs, ticker)
    om = operating_margin(fs)
    sb = sbc_burden(fs, ticker)
    out = {"formula_version": FORMULA_VERSION, "asof": fs.asof, "specialist_status": None,
           "accruals": accruals(fs).to_dict(),
           "cfo_conversion": cc["cfo"].to_dict(), "fcf_conversion": cc["fcf"].to_dict(),
           "operating_margin_current": om["current"].to_dict(),
           "operating_margin_trend": om["trend"].to_dict(),
           "sbc_revenue": sb["revenue"].to_dict(), "sbc_cfo": sb["cfo"].to_dict()}
    states = [out[k]["state"] for k in TIER1_KEYS]
    applicable = [s for s in states if s != "NOT_APPLICABLE"]
    score = sum(1.0 if s == "AVAILABLE" else 0.5 if s == "PARTIAL" else 0.0
                for s in applicable)
    out["evidence_coverage"] = round(score / len(applicable), 2) if applicable else None
    return out
