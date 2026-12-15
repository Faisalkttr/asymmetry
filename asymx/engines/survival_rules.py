"""Survival Risk Engine — point-in-time rules (Phase 2 Step 3A). DIAGNOSTIC ONLY.

Principles (client mandate):
  * Missing is UNKNOWN. A tag that is absent is never zero. CLEARED needs POSITIVE
    evidence: a reported value that clears the test, or an explicit reported zero.
  * Every result carries the evaluation date, formula version, input values,
    accession, filing date, period end and the reasons inputs were missing.
  * Point-in-time: only facts with filed_at <= asof, undimensioned. Where a period was
    restated, the latest filing on or before asof wins; later filings are invisible.
  * Cash-flow / income items are trailing-twelve-month (annual + current YTD - prior YTD).

THRESHOLDS ARE PROVISIONAL. They are not client-approved policy; they are named,
versioned constants so they can be reviewed and frozen BEFORE any results are viewed.

Input rows (dicts, e.g. from facts_raw): tag, value, period_start, period_end,
filed_at, accession, dimension_key, unit.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from asymx.quarterly import _cls

FORMULA_VERSION = "survival-rules-v0.1-provisional"
STALE_DAYS = 150               # balance-sheet / TTM data older than this is stale
SCHEDULE_MAX_AGE_DAYS = 200    # debt schedule (10-K) usable through the next two 10-Qs
THRESHOLDS = dict(
    maturity_cover_min=1.0,    # liquidity / debt due must be >= this to clear
    coverage_trigger=1.5,      # EBIT / interest below this -> TRIGGERED
    coverage_watch=3.0,        # below this (but >= trigger) -> CLEARED with band WATCH
)

SCHED = "LongTermDebtMaturitiesRepaymentsOfPrincipal"
Y1, Y2 = SCHED + "InNextTwelveMonths", SCHED + "InYearTwo"
DEBT_TAGS = ("LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtCurrent", "DebtCurrent",
             "ShortTermBorrowings", "FinanceLeaseLiabilityCurrent",
             "FinanceLeaseLiabilityNoncurrent", "ConvertibleDebt", "ConvertibleNotesPayable")


def _d(x):
    if x is None or isinstance(x, date):
        return x
    return date.fromisoformat(str(x)[:10])


@dataclass
class RiskState:
    status: str                       # TRIGGERED | CLEARED | UNKNOWN
    value: float | None
    evidence: dict = field(default_factory=dict)
    missing_inputs: list = field(default_factory=list)

    def to_dict(self):
        return dict(status=self.status, value=self.value, evidence=self.evidence,
                    missing_inputs=self.missing_inputs)


@dataclass
class Fact:
    tag: str
    value: float
    period_start: date | None
    period_end: date
    filed_at: date
    accession: str | None

    def ref(self):
        return dict(tag=self.tag, value=self.value, period_end=self.period_end.isoformat(),
                    filed_at=self.filed_at.isoformat(), accession=self.accession)


class FactSet:
    """Point-in-time view of one company's facts as of `asof`."""

    def __init__(self, rows, asof):
        self.asof = _d(asof)
        self.rows = []
        for r in rows:
            if r.get("dimension_key") or (r.get("unit") or "USD") != "USD":
                continue
            fa = _d(r.get("filed_at"))
            if fa is None or fa > self.asof or r.get("value") is None or not r.get("period_end"):
                continue
            self.rows.append(Fact(r["tag"], float(r["value"]), _d(r.get("period_start")),
                                  _d(r["period_end"]), fa, r.get("accession")))

    def _versions(self, tag):
        """Latest filing wins per (start, end): restatements/amendments replace originals."""
        best = {}
        for f in self.rows:
            if f.tag != tag:
                continue
            k = (f.period_start, f.period_end)
            cur = best.get(k)
            if cur is None or (f.filed_at, f.accession or "") > (cur.filed_at, cur.accession or ""):
                best[k] = f
        return list(best.values())

    def instant(self, tag, max_age=STALE_DAYS):
        """Latest balance-sheet fact. Returns (fact|None, reason|None)."""
        c = [f for f in self._versions(tag) if f.period_start is None]
        if not c:
            return None, "absent"
        f = max(c, key=lambda f: (f.period_end, f.filed_at, f.accession or ""))
        if (self.asof - f.period_end).days > max_age:
            return None, "stale"
        return f, None

    def ttm(self, tag):
        """Trailing twelve months = annual + current YTD - prior-year YTD.
        Returns (Fact|None, reason|None, parts)."""
        dur = []
        for f in self._versions(tag):
            if f.period_start is None:
                continue
            cls = _cls((f.period_end - f.period_start).days + 1)
            if cls:
                dur.append((cls, f))
        annuals = sorted((f for c, f in dur if c == "annual"), key=lambda f: f.period_end, reverse=True)
        if not annuals:
            return None, "absent", []
        a = annuals[0]
        ytds = [f for c, f in dur if c in ("quarter", "half", "ninemo")
                and abs((f.period_start - (a.period_end + timedelta(days=1))).days) <= 3
                and f.period_end > a.period_end]
        if not ytds:
            if (self.asof - a.period_end).days > STALE_DAYS:
                return None, "stale", [a.ref()]
            return Fact(tag, a.value, a.period_start, a.period_end, a.filed_at, a.accession), None, [a.ref()]
        cur = max(ytds, key=lambda f: f.period_end)
        if (self.asof - cur.period_end).days > STALE_DAYS:
            return None, "stale", [a.ref(), cur.ref()]
        ccls = _cls((cur.period_end - cur.period_start).days + 1)
        prior = [f for c, f in dur if c == ccls
                 and abs((f.period_start - a.period_start).days) <= 7
                 and abs((cur.period_end - f.period_end).days - 365) <= 7]
        if not prior:
            return None, "prior_ytd_missing", [a.ref(), cur.ref()]
        p = max(prior, key=lambda f: f.filed_at)
        v = a.value + cur.value - p.value
        acc = "+".join(x.accession or "?" for x in (a, cur, p))
        return (Fact(tag, v, p.period_end + timedelta(days=1), cur.period_end,
                     max(a.filed_at, cur.filed_at, p.filed_at), acc), None,
                [a.ref(), cur.ref(), p.ref()])


def _ev(fs, **kw):
    return dict(asof=fs.asof.isoformat(), formula_version=FORMULA_VERSION, **kw)


def liquidity(fs):
    """(RiskState-like dict) cash + short-term investments + marketable securities.
    Cash is required; the other two are added only when reported. Restricted cash is
    flagged, not subtracted (the cash tag normally excludes it)."""
    cash, why = fs.instant("CashAndCashEquivalentsAtCarryingValue")
    if cash is None:
        return None, dict(missing=[f"CashAndCashEquivalentsAtCarryingValue ({why})"])
    total, parts, flags, missing = cash.value, [cash.ref()], [], []
    for tag in ("ShortTermInvestments", "MarketableSecuritiesCurrent"):
        f, w = fs.instant(tag)
        if f is None:
            missing.append(f"{tag} ({w})")
        else:
            total += f.value; parts.append(f.ref())
    if missing:
        flags.append("LIQUIDITY_MAY_BE_UNDERSTATED")
    for tag in ("RestrictedCashAndCashEquivalentsAtCarryingValue",):
        f, _ = fs.instant(tag)
        if f is not None and f.value > 0:
            flags.append("RESTRICTED_CASH_PRESENT")
    return total, dict(parts=parts, flags=flags, unreported=missing)


def _compare(fs, due, due_complete, due_ev, label):
    """due = known amount due (a lower bound unless due_complete)."""
    liq, lev = liquidity(fs)
    ev = _ev(fs, due=due, due_complete=due_complete, **due_ev)
    if liq is None:
        if due_complete and due == 0:
            return RiskState("CLEARED", 0.0, ev)
        return RiskState("UNKNOWN", due, ev, lev["missing"])
    ev.update(liquidity=liq, liquidity_inputs=lev["parts"], flags=lev["flags"],
              liquidity_unreported=lev["unreported"])
    need = due * THRESHOLDS["maturity_cover_min"]
    if liq < need:                                    # even a lower bound exceeds liquidity
        return RiskState("TRIGGERED", due, ev)
    if due_complete:
        return RiskState("CLEARED", due, ev)
    return RiskState("UNKNOWN", due, ev,
                     [f"{label}: debt components not all reported"] + due_ev.get("missing", []))


def current_debt_12m(fs):
    """Debt due within 12 months vs liquidity. Balance-sheet current debt and the
    maturity schedule are both read; the larger known amount is used."""
    amounts, complete, ev, missing = [], False, {}, []
    # balance-sheet route
    dc, w = fs.instant("DebtCurrent")
    if dc is not None:
        amounts.append(dc.value); complete = True; ev["debt_current"] = dc.ref()
    else:
        comp, parts, miss = 0.0, [], []
        for tag in ("LongTermDebtCurrent", "ShortTermBorrowings", "FinanceLeaseLiabilityCurrent"):
            f, w2 = fs.instant(tag)
            if f is None:
                miss.append(f"{tag} ({w2})")
            else:
                comp += f.value; parts.append(f.ref())
        if parts:
            amounts.append(comp); ev["composite"] = parts
            if not miss:
                complete = True
            else:
                missing += miss
        else:
            missing += miss + ["DebtCurrent (absent)"]
    # schedule route (LTD principal only; short-term borrowings are separate)
    y1, _ = fs.instant(Y1, SCHEDULE_MAX_AGE_DAYS)
    if y1 is not None:
        stb, _ = fs.instant("ShortTermBorrowings")
        s = y1.value + (stb.value if stb else 0.0)
        amounts.append(s); ev["schedule_y1"] = y1.ref()
        if stb is not None:
            complete = True
        else:
            missing.append("ShortTermBorrowings (needed with schedule)")
    if not amounts:
        return RiskState("UNKNOWN", None, _ev(fs), missing + ["no current-debt tag reported"])
    return _compare(fs, max(amounts), complete, dict(sources=ev, missing=missing), "12m")


def maturity_24m(fs):
    """Debt due within 24 months = year one + year two (+ short-term borrowings)."""
    y1, r1 = fs.instant(Y1, SCHEDULE_MAX_AGE_DAYS)
    y2, r2 = fs.instant(Y2, SCHEDULE_MAX_AGE_DAYS)
    if y1 is None or y2 is None:
        miss = [f"{n} ({r})" for n, f, r in ((Y1, y1, r1), (Y2, y2, r2)) if f is None]
        return RiskState("UNKNOWN", None, _ev(fs), miss)
    if y1.accession != y2.accession or y1.period_end != y2.period_end:
        return RiskState("UNKNOWN", None, _ev(fs, year_one=y1.ref(), year_two=y2.ref()),
                         ["schedule years come from different filings or periods"])
    stb, _ = fs.instant("ShortTermBorrowings")
    due = y1.value + y2.value + (stb.value if stb else 0.0)
    return _compare(fs, due, stb is not None, dict(year_one=y1.ref(), year_two=y2.ref(),
                    missing=[] if stb else ["ShortTermBorrowings (absent)"]), "24m")


def interest_coverage(fs):
    """TTM EBIT / TTM interest. CLEARED/TRIGGERED only on reported numbers."""
    ebit, re_, pe = fs.ttm("OperatingIncomeLoss")
    interest, ri, pi = None, None, []
    for tag in ("InterestExpense", "InterestExpenseDebt"):
        f, r, parts = fs.ttm(tag)
        if f is not None:
            interest, ri, pi = f, None, parts; src = tag; break
        ri = r
    debt_pos, debt_zero = [], []
    for tag in DEBT_TAGS:
        f, _ = fs.instant(tag)
        if f is not None:
            (debt_pos if f.value > 0 else debt_zero).append(f.ref())
    ev = _ev(fs, debt_positive=debt_pos, debt_reported_zero=debt_zero)
    if interest is None:
        # positive evidence of no debt: long-term and current debt both reported, all zero
        lt = any(x["tag"] in ("LongTermDebt", "LongTermDebtNoncurrent") for x in debt_zero)
        cur = any(x["tag"] in ("DebtCurrent", "LongTermDebtCurrent") for x in debt_zero)
        if lt and cur and not debt_pos:
            return RiskState("CLEARED", None, dict(ev, note="reported zero debt, no interest"))
        return RiskState("UNKNOWN", None, ev,
                         [f"interest expense TTM ({ri})"] +
                         (["debt reported but no interest expense"] if debt_pos else []))
    ev.update(interest_source=src, interest=interest.ref(), interest_parts=pi)
    if interest.value < 0:
        return RiskState("UNKNOWN", None, ev, ["negative interest expense (sign anomaly)"])
    if interest.value == 0:
        if debt_pos:
            return RiskState("UNKNOWN", None, ev, ["zero interest reported but debt reported"])
        return RiskState("CLEARED", None, dict(ev, note="explicit zero interest, no debt reported"))
    if ebit is None:
        return RiskState("UNKNOWN", None, ev, [f"OperatingIncomeLoss TTM ({re_})"])
    cov = ebit.value / interest.value
    ev.update(ebit=ebit.ref(), ebit_parts=pe, thresholds=THRESHOLDS)
    if cov < THRESHOLDS["coverage_trigger"]:
        return RiskState("TRIGGERED", cov, ev)
    ev["band"] = "WATCH" if cov < THRESHOLDS["coverage_watch"] else "COMFORTABLE"
    return RiskState("CLEARED", cov, ev)


def convertible_exposure(fs):
    """Convertibles are often reported only by instrument (dimensioned), which this data
    does not carry. Absent tags are UNKNOWN; a reported positive balance is TRIGGERED."""
    vals = []
    for tag in ("ConvertibleDebt", "ConvertibleNotesPayable"):
        f, _ = fs.instant(tag)
        if f is not None:
            vals.append(f)
    if not vals:
        return RiskState("UNKNOWN", None, _ev(fs),
                         ["convertible balance not observable (tags absent or dimensioned)"])
    tot = max(f.value for f in vals)            # the tags overlap; do not add them
    st = "TRIGGERED" if tot > 0 else "CLEARED"
    return RiskState(st, tot, _ev(fs, inputs=[f.ref() for f in vals]))
