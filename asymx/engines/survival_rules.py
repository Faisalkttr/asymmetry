"""Survival Risk Engine — policy survival-v1.0 (frozen 2026-12-16).

Answers one question per company per factor: is there evidence of risk
(TRIGGERED), evidence of safety (CLEARED), or insufficient data (UNKNOWN)?
A missing input is never zero. A result clears only on positive evidence:
a REPORTED zero clears; an ABSENT tag is UNKNOWN.
Everything is read as of an evaluation date; later filings are invisible.

Client decisions embedded (15-16 Dec):
  1.5x share discontinuity: OFF for within-filing multi-year comparisons
  (flag EXTREME_DILUTION_REVIEW instead); ON for 1-year and post-filing.
  Current 1-year dilution uses quarterly YoY basic weighted-average shares,
  labelled weighted_average_basic_quarterly_yoy; annual and period-end
  figures reported alongside, never silently substituted.
  Net debt is DESCRIPTIVE ONLY: it never triggers. Complete measurement ->
  CLEARED (measurement complete, not 'no risk'); incomplete -> UNKNOWN
  carrying a lower bound that may never clear.
  $1M liquidity floor gates ratio DISPLAY only; a dollar shortfall above
  liquidity triggers regardless, so suppression cannot hide a trigger.
  Severity is a band field (NONE/WATCH/HIGH/SEVERE/VERIFY). A warning never
  escalates to TRIGGERED on its own.

PIT selection amendment (17 Dec, requires client sign-off):
  Form precedence. A periodic report (10-K/10-Q family) outranks an 8-K,
  which outranks everything else including DEF 14A. Within a tier, latest
  filing wins. Reason: DEF 14A pay-versus-performance tables re-tag
  NetIncomeLoss, sometimes at 1000x scale (JAKK 0001185185-26-001465,
  HPK 0001437749-26-014193), and a later proxy was displacing the audited
  10-K figure for the same fiscal year. Rows without a form are tier 3,
  so readers that do not select `form` behave exactly as before.

STRICT_MINOR_DEBT_COMPONENTS is deliberately absent: the lower-bound method
replaced it, and a flag that could silently mean 'missing is zero' must not
exist in this file.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

FORMULA_VERSION = "survival-v1.0"
STATUSES = ("TRIGGERED", "CLEARED", "UNKNOWN")
BANDS = ("NONE", "WATCH", "HIGH", "SEVERE", "VERIFY")

# ---- tags ---------------------------------------------------------------
CASH = "CashAndCashEquivalentsAtCarryingValue"
STI = "ShortTermInvestments"
MSC = "MarketableSecuritiesCurrent"
DEBT_CURRENT = "DebtCurrent"
LTD_CURRENT = "LongTermDebtCurrent"
ST_BORROW = "ShortTermBorrowings"
LTD = "LongTermDebt"
LTD_NONCURRENT = "LongTermDebtNoncurrent"
FL_CURRENT = "FinanceLeaseLiabilityCurrent"
FL_NONCURRENT = "FinanceLeaseLiabilityNoncurrent"
Y1 = "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths"
Y2 = "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo"
CONV = "ConvertibleDebt"
CONV_NOTES = "ConvertibleNotesPayable"
OCF = "NetCashProvidedByUsedInOperatingActivities"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
EBIT = "OperatingIncomeLoss"
INT = "InterestExpense"
INT_DEBT = "InterestExpenseDebt"
BASIC = "WeightedAverageNumberOfSharesOutstandingBasic"
BS_SHARES = "CommonStockSharesOutstanding"
COVER_SHARES = "EntityCommonStockSharesOutstanding"

# ---- frozen thresholds (survival-v1.0) ----------------------------------
RUNWAY_TRIGGER_MONTHS = 12
INTEREST_TRIGGER = 1.5
INTEREST_WATCH_UPPER = 3.0
CASH_STALE_DAYS = 200
CASHFLOW_STALE_DAYS = 150
SCHEDULE_STALE_DAYS = 200
SHARE_CURRENT_DAYS = 150
SHARE_STALE_WARN_DAYS = 200
SHARE_HISTORY_DAYS = 460
DILUTION_1Y_WATCH = 0.10
DILUTION_ANNUAL_WATCH = 0.05
DILUTION_ANNUAL_TRIGGER = 0.10
DILUTION_ANNUAL_SEVERE = 0.20
SHARE_DISCONTINUITY = 1.5
POST_FILING_WATCH = 0.10
RATIO_FLOOR_USD = 1_000_000
FUTURE_DATE_TOLERANCE_DAYS = 45
QUARTER = (75, 120)
ANNUAL = (350, 380)
YTD = (75, 295)
YTD_START_TOLERANCE_DAYS = 7
YTD_LENGTH_TOLERANCE_DAYS = 7   # 52/53-week years start within days of the prior year end

# ---- form precedence (PIT amendment, 17 Dec) ----------------------------
from asymx.forms import TIER1_FORMS, TIER2_FORMS, form_tier  # single source of truth


def _d(s):
    y, m, dd = map(int, str(s or "")[:10].split("-"))
    return date(y, m, dd)


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _num(v):
    if v is None:
        return None
    f = float(v)
    return None if f != f or f in (float("inf"), float("-inf")) else f


@dataclass
class State:
    status: str
    value: float | None = None
    band: str = "NONE"
    evidence: dict = field(default_factory=dict)
    missing_inputs: list = field(default_factory=list)

    def to_dict(self):
        ev = {}
        for k, v in self.evidence.items():
            ev[k] = _num(v) if isinstance(v, Decimal) else v
        return dict(status=self.status, value=_num(self.value), band=self.band,
                    evidence=ev, missing_inputs=list(self.missing_inputs))


@dataclass
class Obs:
    tag: str
    unit: str
    value: Decimal
    period_start: str | None
    period_end: str
    accession: str
    filed_at: str
    form: str = ""
    tier: int = 3

    def days(self):
        if not self.period_start:
            return None
        return (_d(self.period_end) - _d(self.period_start)).days + 1


class FactSet:
    """Point-in-time view of raw facts.

    Winner per economic period: lowest form tier first (periodic report, then
    8-K, then everything else incl. DEF 14A), then latest filing. A later proxy
    never displaces an earlier 10-K. Ignores dimensioned facts, rows filed after
    the as-of date, and rows whose period end is implausibly far after their own
    filing (the 2034-dated cover-page class of typo).
    """

    def __init__(self, rows, asof):
        self.asof = str(asof)
        best = {}
        for r in rows:
            if not r.get("filed_at") or str(r["filed_at"]) > self.asof:
                continue
            if r.get("dimension_key"):
                continue
            if r.get("period_end") and _d(r["period_end"]) > _d(r["filed_at"]) + timedelta(FUTURE_DATE_TOLERANCE_DAYS):
                continue
            o = Obs(r["tag"], r.get("unit") or "USD", _dec(r["value"]),
                    r.get("period_start"), r["period_end"],
                    r.get("accession"), str(r["filed_at"]),
                    str(r.get("form") or "").strip(), form_tier(r.get("form")))
            k = (o.tag, o.unit, str(o.period_start), o.period_end)
            cur = best.get(k)
            # lower form tier wins outright; within a tier, latest filing wins.
            # same filing and same period with different values is resolved by
            # value, never by arrival order (shuffle-invariant)
            if cur is None:
                best[k] = o
            elif o.tier < cur.tier:
                best[k] = o
            elif o.tier == cur.tier and (o.filed_at, str(o.accession), str(o.value)) > (
                    cur.filed_at, str(cur.accession), str(cur.value)):
                best[k] = o
        self._obs = list(best.values())

    def _cand(self, tag, unit=None):
        out = [o for o in self._obs if o.tag == tag and (unit is None or o.unit == unit)]
        # full key, so the result never depends on the order rows arrived in
        return sorted(out, key=lambda o: (o.period_end, str(o.period_start), o.unit,
                                          o.filed_at, str(o.accession)))

    def instant(self, tag, unit=None):
        """Latest instant observation. unit=None accepts any unit (callers
        that care about currency or shares pass it explicitly)."""
        obs = [o for o in self._cand(tag, unit) if not o.period_start]
        if not obs:
            return None, None
        o = obs[-1]
        return o, dict(accession=o.accession, filed_at=o.filed_at, period_end=o.period_end)

    def ttm(self, tag, unit="USD"):
        """Trailing twelve months = annual + current YTD - prior-year YTD.
        Returns (obs, why, parts). A nine-month figure is never an annual."""
        obs = [o for o in self._cand(tag, unit) if o.period_start]
        annual = [o for o in obs if o.days() and ANNUAL[0] <= o.days() <= ANNUAL[1]]
        if not annual:
            return None, "no_annual", []
        a = annual[-1]
        # Current YTD = cumulative since the fiscal year began: it STARTS right after the annual
        # period ended. A 10-Q also reports the discrete quarter (same end date, shorter span);
        # that is never a YTD, and picking it depended on row order.
        a_end = _d(a.period_end)
        ytd = [o for o in obs if o.days() and YTD[0] <= o.days() <= YTD[1]
               and o.period_end > a.period_end and o.period_start > a.period_start
               and 0 <= (_d(o.period_start) - a_end).days <= YTD_START_TOLERANCE_DAYS + 1]
        if not ytd:
            return a, None, [a]
        y = max(ytd, key=lambda o: (o.period_end, o.days()))
        # Prior-year YTD: same fiscal-year start as the annual, same length. 52/53-week filers
        # can differ by a few days in start and length, so a small tolerance applies; the
        # closest match wins (exact matches always beat tolerant ones).
        prior = [o for o in obs if o.days() and o.period_end < a.period_end
                 and abs((_d(o.period_start) - _d(a.period_start)).days) <= YTD_START_TOLERANCE_DAYS
                 and abs(o.days() - y.days()) <= YTD_LENGTH_TOLERANCE_DAYS]
        # A candidate shadowed by a longer period that ends the same day and starts earlier is a
        # successor stub (the pit.py SUCCESSOR_STUB_SUSPECTED pattern), never a prior-year leg.
        # EXCEPTION: a candidate that starts exactly on the annual period's start is by construction
        # in the same fiscal-year lineage, so it cannot be a successor stub (a stub starts after
        # the annual start). Without this, a longer calendar row ending the same day (AMSC's
        # 273-day period) wrongly discarded the correct 183-day prior-YTD leg.
        prior = [o for o in prior if str(o.period_start) == str(a.period_start) or not any(
            q.period_end == o.period_end and q.period_start and q.period_start < o.period_start
            and q.days() > o.days() for q in obs)]
        if not prior:
            return None, "prior_ytd_missing", [a, y]
        p = min(prior, key=lambda o: (abs((_d(o.period_start) - _d(a.period_start)).days)
                                      + abs(o.days() - y.days()), -_d(o.period_end).toordinal()))
        val = a.value + y.value - p.value
        return Obs(tag, unit, val, y.period_start, y.period_end, y.accession, y.filed_at,
                   y.form, y.tier), None, [a, y, p]

    def age(self, o):
        return (_d(self.asof) - _d(o.period_end)).days

    def liquidity(self):
        cash, csrc = self.instant(CASH, "USD")
        if cash is None:
            return None, ["unrestricted cash absent"], {}
        if self.age(cash) > CASH_STALE_DAYS:
            return None, ["unrestricted cash stale"], {}
        flags, sources = [], {"cash": csrc}
        total = cash.value
        for tag, key in ((STI, "short_term_investments"), (MSC, "marketable_securities_current")):
            o, src = self.instant(tag, "USD")
            if o is not None and self.age(o) <= CASH_STALE_DAYS:
                total += o.value
                sources[key] = src
            else:
                flags.append("LIQUIDITY_MAY_BE_UNDERSTATED")
        return total, list(dict.fromkeys(flags)), sources

    def total_debt(self):
        """Non-overlapping hierarchy. Returns (total, complete, missing)."""
        got = {}
        for tag in (LTD, LTD_NONCURRENT, DEBT_CURRENT, LTD_CURRENT, ST_BORROW, FL_CURRENT, FL_NONCURRENT):
            o, src = self.instant(tag, "USD")
            if o is not None and self.age(o) <= CASH_STALE_DAYS:
                got[tag] = o.value
        minors = (ST_BORROW, FL_CURRENT, FL_NONCURRENT)
        missing = [t for t in minors if t not in got]
        if LTD in got:
            base = got[LTD]
        elif LTD_NONCURRENT in got or DEBT_CURRENT in got:
            base = got.get(LTD_NONCURRENT, Decimal(0)) + got.get(DEBT_CURRENT, Decimal(0))
        else:
            return None, False, [LTD, LTD_NONCURRENT, DEBT_CURRENT] + missing
        total = base
        if not (DEBT_CURRENT in got and LTD not in got):
            if ST_BORROW in got:
                total += got[ST_BORROW]
        for t in (FL_CURRENT, FL_NONCURRENT):
            if t in got:
                total += got[t]
        return total, not missing, missing


def liquidity(fset):
    """Module-level access to the liquidity triple (value, flags, sources)."""
    return fset.liquidity()


def total_debt(fset):
    """Module-level access to the debt triple (total, complete, missing)."""
    return fset.total_debt()


def current_debt_12m(fs):
    liq, lflags, lsources = fs.liquidity()
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=list(lflags), sources=lsources)
    if liq is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=list(lflags) or ["liquidity"])
    ev["liquidity"] = _num(liq)
    dc, dsrc = fs.instant(DEBT_CURRENT, "USD")
    if dc is not None and fs.age(dc) <= CASH_STALE_DAYS:
        ev["sources"]["debt_current"] = dsrc
        if dc.value == 0:
            return State("CLEARED", 0.0, evidence=ev)
        due, complete = dc.value, True
    else:
        y1, s1 = fs.instant(Y1, "USD")
        stb, s2 = fs.instant(ST_BORROW, "USD")
        if y1 is not None and s1:
            if stb is None:
                ev["sources"]["schedule_y1"] = s1
                return State("UNKNOWN", None, evidence=ev,
                             missing_inputs=["ShortTermBorrowings (schedule excludes it)"])
            ev["sources"].update(schedule_y1=s1, short_term_borrowings=s2)
            due, complete = y1.value + stb.value, True
        else:
            parts, tot = {}, Decimal(0)
            for tag, key in ((LTD_CURRENT, "ltd_current"), (ST_BORROW, "short_term_borrowings"),
                             (FL_CURRENT, "finance_lease_current")):
                o, s = fs.instant(tag, "USD")
                if o is not None:
                    parts[key] = s
                    tot += o.value
            if not parts:
                return State("UNKNOWN", None, evidence=ev,
                             missing_inputs=[DEBT_CURRENT, Y1, LTD_CURRENT, ST_BORROW, FL_CURRENT])
            ev["sources"].update(parts)
            if tot == 0:
                return State("UNKNOWN", 0.0, evidence=ev,
                             missing_inputs=["complete current-debt coverage"])
            due, complete = tot, False
    ev["debt_due_12m"] = _num(due)
    if due > liq:
        return State("TRIGGERED", _num(due), band="HIGH", evidence=ev)
    if complete:
        return State("CLEARED", _num(due), evidence=ev)
    ev["flags"].append("INCOMPLETE_COMPONENTS")
    return State("UNKNOWN", _num(due), evidence=ev, missing_inputs=["complete current-debt coverage"])


def maturity_24m(fs):
    liq, lflags, lsources = fs.liquidity()
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=list(lflags), sources=lsources)
    if liq is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=list(lflags) or ["liquidity"])
    ev["liquidity"] = _num(liq)
    y1, s1 = fs.instant(Y1, "USD")
    y2, s2 = fs.instant(Y2, "USD")
    if y1 is None and y2 is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=[Y1, Y2])
    if y1 is None or y2 is None or s1["accession"] != s2["accession"] or s1["period_end"] != s2["period_end"]:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["both maturity years from one filing"])
    if fs.age(y1) > SCHEDULE_STALE_DAYS:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["maturity schedule stale"])
    stb, s3 = fs.instant(ST_BORROW, "USD")
    ev["sources"].update(schedule_y1=s1, schedule_y2=s2)
    due = y1.value + y2.value
    if stb is not None:
        due += stb.value
        ev["sources"]["short_term_borrowings"] = s3
        complete = True
    else:
        complete = False
    ev["debt_due_24m"] = _num(due)
    if due > liq:
        return State("TRIGGERED", _num(due), band="HIGH", evidence=ev)
    if complete:
        return State("CLEARED", _num(due), evidence=ev)
    ev["flags"].append("INCOMPLETE_COMPONENTS")
    return State("UNKNOWN", _num(due), evidence=ev, missing_inputs=[ST_BORROW])


def interest_coverage(fs):
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={})
    ebit, why, parts = fs.ttm(EBIT)
    interest, iwhy, iparts = fs.ttm(INT)
    source = INT
    if interest is None:
        interest, iwhy2, iparts = fs.ttm(INT_DEBT)
        source = INT_DEBT
    debt, complete, missing = fs.total_debt()

    # A REPORTED ZERO interest figure is positive evidence of no debt-service
    # burden: it clears. Only a reported POSITIVE debt makes zero interest
    # suspicious (capitalised interest, untagged fees) -> UNKNOWN.
    if interest is not None and interest.value == 0:
        if debt is not None and debt > 0:
            return State("UNKNOWN", None, evidence=ev,
                         missing_inputs=["interest expense despite reported debt"])
        return State("CLEARED", None, evidence=ev)

    # No interest figure at all: only a REPORTED ZERO debt position clears,
    # because that is positive evidence there is nothing to service.
    # No debt tags at all is absence of evidence -> UNKNOWN.
    if interest is None:
        if debt is not None and debt > 0:
            return State("UNKNOWN", None, evidence=ev,
                         missing_inputs=["interest expense (debt reported)"])
        if debt is not None and debt == 0:
            return State("CLEARED", None, evidence=ev)
        return State("UNKNOWN", None, evidence=ev,
                     missing_inputs=["interest expense", "debt position"])

    if ebit is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["trailing operating income"])

    ev["interest_source"] = source
    cov = ebit.value / interest.value
    ev["coverage"] = _num(cov)
    ev["band"] = "WATCH" if cov < INTEREST_WATCH_UPPER else "COMFORTABLE"
    if cov < INTEREST_TRIGGER:
        return State("TRIGGERED", _num(cov), band="HIGH", evidence=ev)
    band = "WATCH" if cov < INTEREST_WATCH_UPPER else "NONE"
    return State("CLEARED", _num(cov), band=band, evidence=ev)


def convertible_exposure(fs):
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={})
    vals = {}
    for tag in (CONV, CONV_NOTES):
        o, s = fs.instant(tag, "USD")
        if o is not None:
            vals[tag] = (o.value, s)
    if not vals:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=[CONV, CONV_NOTES])
    tag = max(vals, key=lambda t: vals[t][0])   # tags overlap: max, never sum
    ev["sources"] = {t: vals[t][1] for t in vals}
    if vals[tag][0] > 0:
        return State("TRIGGERED", _num(vals[tag][0]), band="HIGH", evidence=ev)
    return State("CLEARED", 0.0, evidence=ev)


def cash_runway(fs):
    liq, lflags, lsources = fs.liquidity()
    base = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=list(lflags), sources=lsources)
    if liq is None:
        miss = list(lflags) or ["liquidity"]
        return {"operating": State("UNKNOWN", None, evidence=dict(base), missing_inputs=list(miss)),
                "fcf": State("UNKNOWN", None, evidence=dict(base), missing_inputs=list(miss))}
    ocf, why, _ = fs.ttm(OCF)
    cap, cwhy, _ = fs.ttm(CAPEX)
    ev = dict(base)
    ev["liquidity"] = _num(liq)
    if ocf is None:
        miss = ["trailing operating cash flow"]
        return {"operating": State("UNKNOWN", None, evidence=dict(ev), missing_inputs=list(miss)),
                "fcf": State("UNKNOWN", None, evidence=dict(ev), missing_inputs=list(miss))}
    ev["ttm_operating_cash_flow"] = _num(ocf.value)
    if ocf.value >= 0:
        op = State("CLEARED", None, evidence=dict(ev))
        if cap is None:
            fcf = State("UNKNOWN", None, evidence=dict(ev), missing_inputs=[CAPEX])
        elif ocf.value - cap.value >= 0:
            fcf = State("CLEARED", None, evidence=dict(ev))
        else:
            burn = abs(ocf.value - cap.value) / 12
            months = liq / burn
            trig = months < RUNWAY_TRIGGER_MONTHS
            fev = dict(ev)
            fev["ttm_free_cash_flow"] = _num(ocf.value - cap.value)
            fcf = State("TRIGGERED" if trig else "CLEARED", _num(months),
                        band="HIGH" if trig else "NONE", evidence=fev)
        return {"operating": op, "fcf": fcf}
    burn = abs(ocf.value) / 12
    months = liq / burn
    trig = months < RUNWAY_TRIGGER_MONTHS
    op = State("TRIGGERED" if trig else "CLEARED", _num(months),
               band="HIGH" if trig else "NONE", evidence=dict(ev))
    if cap is None:
        fev = dict(ev)
        fev["note"] = f"AT MOST {_num(months):.1f} months: capex missing, FCF burn >= operating burn"
        fev["flags"] = fev["flags"] + [CAPEX + "_MISSING"]
        fcf = State("TRIGGERED" if trig else "UNKNOWN", _num(months),
                    band="HIGH" if trig else "NONE", evidence=fev, missing_inputs=[CAPEX])
    else:
        fcfv = ocf.value - cap.value
        fev = dict(ev)
        fev["ttm_free_cash_flow"] = _num(fcfv)
        if fcfv >= 0:
            fcf = State("CLEARED", None, evidence=fev)
        else:
            fb = abs(fcfv) / 12
            fm = liq / fb
            ftrig = fm < RUNWAY_TRIGGER_MONTHS
            fcf = State("TRIGGERED" if ftrig else "CLEARED", _num(fm),
                        band="HIGH" if ftrig else "NONE", evidence=fev)
    return {"operating": op, "fcf": fcf}


def net_debt(fs):
    """DESCRIPTIVE ONLY (client Decision 3): never TRIGGERED.
    Complete measurement -> CLEARED (measurement complete, not 'no risk').
    Incomplete -> UNKNOWN carrying a lower bound; may never clear."""
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={})
    total, complete, missing = fs.total_debt()
    cash, csrc = fs.instant(CASH, "USD")
    liq, lflags, lsources = fs.liquidity()
    if total is None:
        ev["debt_unreported"] = True
        return State("UNKNOWN", None, evidence=ev, missing_inputs=missing)
    ev["debt_unreported"] = False
    ev["total_debt"] = _num(total)
    ev["missing_components"] = missing
    if cash is not None:
        ev["unrestricted_cash"] = _num(cash.value)
        ev["sources"]["cash"] = csrc
    if liq is not None:
        ev["net_debt_liquidity_basis"] = _num(total - liq)
    if not complete:
        ev["flags"].append("INCOMPLETE_COMPONENTS")
        val = _num(total - cash.value) if cash is not None else None
        if val is not None and cash is not None and val > _num(cash.value):
            ev["flags"].append("NET_DEBT_LOWER_BOUND_EXCEEDS_CASH")
        return State("UNKNOWN", val, evidence=ev, missing_inputs=missing)
    return State("CLEARED", _num(total - cash.value) if cash is not None else None, evidence=ev)


def _share_pairs(fs, cls):
    """(cur, prior, accession) same-filing pairs for a duration class."""
    obs = [o for o in fs._cand(BASIC, "shares") if o.days() and cls[0] <= o.days() <= cls[1]]
    out = []
    by_acc = {}
    for o in obs:
        by_acc.setdefault(o.accession, []).append(o)
    for acc, group in by_acc.items():
        group.sort(key=lambda o: o.period_end)
        for i in range(1, len(group)):
            cur, prior = group[i], group[i - 1]
            if 340 <= (_d(cur.period_end) - _d(prior.period_end)).days <= 390:
                out.append((cur, prior, acc))
    out.sort(key=lambda t: t[0].period_end)
    return out


def _annual_points(fs):
    by_acc = {}
    for o in fs._cand(BASIC, "shares"):
        if o.days() and ANNUAL[0] <= o.days() <= ANNUAL[1]:
            by_acc.setdefault(o.accession, []).append(o)
    best = None
    for acc, group in by_acc.items():
        group.sort(key=lambda o: o.period_end)
        if best is None or group[-1].period_end > best[-1].period_end:
            best = group
    return best or []


def dilution(fs, horizon):
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={})
    if horizon == 1:
        pairs = _share_pairs(fs, QUARTER)
        if pairs:
            cur, prior, acc = pairs[-1]
            age = fs.age(cur)
            if age > SHARE_STALE_WARN_DAYS:
                return State("UNKNOWN", None, evidence=ev, missing_inputs=["current share data stale"])
            if age > SHARE_CURRENT_DAYS:
                ev["flags"].append("SHARE_DATA_STALE_WARNING")
            basis = "weighted_average_basic_quarterly_yoy"
        else:
            pts = _annual_points(fs)
            basis = "weighted_average_basic_annual_yoy"
            if len(pts) < 2 or fs.age(pts[-1]) > SHARE_STALE_WARN_DAYS:
                return State("UNKNOWN", None, evidence=ev,
                             missing_inputs=["current share data stale or absent"])
            cur, prior, acc = pts[-1], pts[-2], pts[-1].accession
        if prior.value == 0:
            return State("UNKNOWN", None, evidence=ev,
                         missing_inputs=["prior-year share count is zero"])
        ratio = cur.value / prior.value
        ev.update(source_accession=acc, share_basis=basis, measurement_period_years=1,
                  periods=[prior.period_end, cur.period_end])
        if ratio >= SHARE_DISCONTINUITY or ratio <= 1 / SHARE_DISCONTINUITY:
            ev["flags"].append("SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION")
            return State("UNKNOWN", None, band="VERIFY", evidence=ev,
                         missing_inputs=["share basis unverifiable (split/merger suspected)"])
        change = ratio - 1
        ev["dilution_1y"] = _num(change)
        band = "WATCH" if change > DILUTION_1Y_WATCH else "NONE"
        return State("CLEARED", _num(change), band=band, evidence=ev)
    pts = _annual_points(fs)
    if len(pts) < horizon + 1 or fs.age(pts[-1]) > SHARE_HISTORY_DAYS:
        return State("UNKNOWN", None, evidence=ev,
                     missing_inputs=[f"{horizon}+1 comparable annual share points"])
    cur, first = pts[-1], pts[-1 - horizon]
    if first.value == 0:
        return State("UNKNOWN", None, evidence=ev,
                     missing_inputs=["earliest annual share count is zero"])
    ev.update(source_accession=cur.accession, share_basis="basic_weighted_average",
              measurement_period_years=horizon, periods=[first.period_end, cur.period_end])
    ratio = cur.value / first.value
    annualized = ratio ** (Decimal(1) / Decimal(horizon)) - 1
    ev["annualized"] = _num(annualized)
    if ratio >= SHARE_DISCONTINUITY or ratio <= 1 / SHARE_DISCONTINUITY:
        ev["flags"].append("EXTREME_DILUTION_REVIEW")   # within-filing: warning, not quarantine
    a = annualized
    if a > DILUTION_ANNUAL_SEVERE:
        return State("TRIGGERED", _num(a), band="SEVERE", evidence=ev)
    if a > DILUTION_ANNUAL_TRIGGER:
        return State("TRIGGERED", _num(a), band="HIGH", evidence=ev)
    if a > DILUTION_ANNUAL_WATCH:
        return State("CLEARED", _num(a), band="WATCH", evidence=ev)
    return State("CLEARED", _num(a), band="NONE", evidence=ev)


def dilution_assessment(fs):
    one = dilution(fs, 1)
    multi, years = None, None
    for h in (3, 2):
        st = dilution(fs, h)
        if st.status != "UNKNOWN":
            multi, years = st, h
            break
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[],
              dilution_1y=one.evidence.get("dilution_1y"),
              dilution_2y=None, dilution_3y=None,
              annualized_dilution=None, measurement_period_years=None,
              share_basis="basic_weighted_average",
              one_year_basis=one.evidence.get("share_basis"),
              source_accession=(multi or one).evidence.get("source_accession"))
    if multi is not None:
        ev["annualized_dilution"] = multi.evidence.get("annualized")
        ev["measurement_period_years"] = years
        ev[f"dilution_{years}y"] = multi.value
        ev["source_accession"] = multi.evidence.get("source_accession")
    flags = list(dict.fromkeys(one.evidence.get("flags", [])
                               + (multi.evidence.get("flags", []) if multi else [])))
    ev["flags"] = flags
    if one.band == "VERIFY":
        return State("UNKNOWN", one.value, band="VERIFY", evidence=ev, missing_inputs=one.missing_inputs)
    if multi is None:
        band = "WATCH" if one.band == "WATCH" else "NONE"
        return State("UNKNOWN", None, band=band, evidence=ev,
                     missing_inputs=["comparable multi-year share observations"])
    band = multi.band
    if one.band == "WATCH" and band == "NONE":
        band = "WATCH"
    return State(multi.status, multi.value, band=band, evidence=ev, missing_inputs=multi.missing_inputs)


def post_filing_issuance(fs):
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={})
    bs, bsrc = fs.instant(BS_SHARES, "shares")
    cv, csrc = fs.instant(COVER_SHARES, "shares")
    if bs is None or cv is None:
        return State("UNKNOWN", None, evidence=ev,
                     missing_inputs=["balance-sheet or cover-page share count"])
    if cv.period_end <= bs.period_end:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["cover count newer than balance sheet"])
    ev["sources"] = dict(balance_sheet=bsrc, cover_page=csrc)
    if bs.value == 0:
        return State("UNKNOWN", None, evidence=ev,
                     missing_inputs=["balance-sheet share count is zero"])
    ratio = cv.value / bs.value
    if ratio >= SHARE_DISCONTINUITY or ratio <= 1 / SHARE_DISCONTINUITY:
        ev["flags"].append("SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION")
        return State("UNKNOWN", None, band="VERIFY", evidence=ev,
                     missing_inputs=["split indistinguishable from issuance"])
    change = ratio - 1
    ev["change"] = _num(change)
    band = "WATCH" if change > POST_FILING_WATCH else "NONE"
    return State("CLEARED", _num(change), band=band, evidence=ev)


def financing_dependency(fs):
    ev = dict(asof=fs.asof, formula_version=FORMULA_VERSION, flags=[], sources={},
              shortfall_basis="trailing_12m_proxy",
              overlaps=["cash_runway", "debt_due_12m"])
    liq, lflags, lsources = fs.liquidity()
    if liq is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=list(lflags) or ["liquidity"])
    ev["liquidity"] = _num(liq)
    ocf, why, _ = fs.ttm(OCF)
    cap, cwhy, _ = fs.ttm(CAPEX)
    if ocf is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["trailing operating cash flow"])
    bound = cap is None
    fcf = None if bound else ocf.value - cap.value
    shortfall = max(Decimal(0), -fcf) if fcf is not None else max(Decimal(0), -ocf.value)
    ev["fcf_shortfall"] = _num(shortfall)
    if bound:
        ev["flags"].append("SHORTFALL_IS_LOWER_BOUND")
    d12 = current_debt_12m(fs)
    if d12.status == "UNKNOWN" and d12.value is None:
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["debt due in 12 months"])
    due = Decimal(str(d12.value or 0))
    needs = shortfall + due
    ev["debt_due_12m"] = _num(due)
    ev["funding_need"] = _num(needs)
    if needs > liq:
        # Dollar comparison triggers regardless of the ratio floor.
        if liq >= RATIO_FLOOR_USD:
            ev["ratio"] = _num(needs / liq)
            return State("TRIGGERED", _num(needs / liq), band="HIGH", evidence=ev)
        ev["ratio"] = None
        ev["flags"].append("LOW_LIQUIDITY_DENOMINATOR")
        return State("TRIGGERED", None, band="HIGH", evidence=ev)
    if liq < RATIO_FLOOR_USD:
        ev["ratio"] = None
        ev["flags"].append("LOW_LIQUIDITY_DENOMINATOR")
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["meaningful liquidity denominator"])
    if bound:
        ev["ratio"] = _num(needs / liq)
        return State("UNKNOWN", None, evidence=ev, missing_inputs=["complete free-cash-flow shortfall"])
    ev["ratio"] = _num(needs / liq)
    return State("CLEARED", _num(needs / liq), evidence=ev)
