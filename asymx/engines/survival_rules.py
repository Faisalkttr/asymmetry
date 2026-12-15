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

FORMULA_VERSION = "survival-v1.0"
STALE_DAYS = 150               # balance-sheet / TTM data older than this is stale
SCHEDULE_MAX_AGE_DAYS = 200    # debt schedule (10-K) usable through the next two 10-Qs
THRESHOLDS = dict(
    maturity_cover_min=1.0,    # liquidity / debt due must be >= this to clear
    coverage_trigger=1.5,      # EBIT / interest below this -> TRIGGERED
    coverage_watch=3.0,        # below this (but >= trigger) -> CLEARED with band WATCH
    runway_min_months=12,      # runway below this -> TRIGGERED
    net_debt_over_liquidity=1.0,   # net debt above liquidity x this -> TRIGGERED
    dilution_1y=0.10,          # 1-year basic-share growth above this -> band WATCH (never a trigger)
    dilution_annual_watch=0.05,    # annualized multi-year: above -> CLEARED + WATCH
    dilution_annual_trigger=0.10,  # above -> TRIGGERED, band HIGH
    dilution_annual_severe=0.20,   # above -> TRIGGERED, band SEVERE
    share_current_days=150,    # current (1-year) share data: <= current, then stale-warning ...
    share_stale_days=200,      # ... beyond this -> UNKNOWN (multi-year history may be older)
    share_history_max_days=460,
    post_filing_issuance=0.10, # cover-page count vs balance-sheet count -> band WATCH
    split_like_ratio=1.5,      # share-count ratio beyond this (either way) -> UNKNOWN + VERIFY
    min_liquidity_usd=1_000_000,   # ratio-validity floor only, NOT a safe-liquidity level
    financing_dependency=1.0,  # (trailing FCF shortfall + debt due 12m) / liquidity above this
)
# Policy: when the main debt line is reported but a minor component tag (short-term
# borrowings, finance leases) is absent, is the component "unreported" (blocks CLEARED)?
STRICT_MINOR_DEBT_COMPONENTS = True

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
    band: str = "NONE"                # NONE | WATCH | HIGH | SEVERE | VERIFY (never a status)

    def to_dict(self):
        return dict(status=self.status, value=self.value, band=self.band,
                    evidence=self.evidence, missing_inputs=self.missing_inputs)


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
            if r.get("dimension_key") or (r.get("unit") or "USD") not in ("USD", "shares"):
                continue
            fa = _d(r.get("filed_at"))
            if fa is None or fa > self.asof or r.get("value") is None or not r.get("period_end"):
                continue
            pe = _d(r["period_end"])
            # A measurement cannot be dated after the filing that reports it (small tolerance for
            # cover-page dates) nor after the as-of date: such facts are filer typos (e.g. a
            # cover-page share count dated 2034) and would otherwise look "latest" forever.
            if pe > self.asof or pe > fa + timedelta(days=7):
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


# ----------------------------------------------------------------------------------
# Remaining factors: cash runway, net debt, dilution, financing dependency
# ----------------------------------------------------------------------------------
OCF = "NetCashProvidedByUsedInOperatingActivities"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
BASIC = "WeightedAverageNumberOfSharesOutstandingBasic"


def _flows(fs):
    """TTM operating cash flow and capex (capex is a positive payment)."""
    ocf, r_o, p_o = fs.ttm(OCF)
    capex, r_c, p_c = fs.ttm(CAPEX)
    if capex is not None and capex.value < 0:
        capex, r_c = None, "negative capex (sign anomaly)"
    return ocf, r_o, p_o, capex, r_c, p_c


def cash_runway(fs):
    """Two independent runways (operating and free cash flow). No division by zero: a
    company with no burn is CLEARED with value None. Months = liquidity / (TTM burn / 12)."""
    ocf, r_o, p_o, capex, r_c, p_c = _flows(fs)
    liq, lev = liquidity(fs)
    need = THRESHOLDS["runway_min_months"]
    base = _ev(fs, ocf_parts=p_o, capex_parts=p_c, min_months=need)
    if liq is not None:
        base.update(liquidity=liq, liquidity_inputs=lev["parts"], flags=lev["flags"],
                    liquidity_unreported=lev["unreported"])

    def burning(burn, extra):
        if liq is None:
            return RiskState("UNKNOWN", None, dict(base, **extra), lev["missing"])
        months = liq / (burn / 12.0)
        return RiskState("TRIGGERED" if months < need else "CLEARED", months,
                         dict(base, monthly_burn=burn / 12.0, **extra))

    if ocf is None:
        op = RiskState("UNKNOWN", None, base, [f"{OCF} TTM ({r_o})"])
    elif ocf.value >= 0:
        op = RiskState("CLEARED", None, dict(base, ocf=ocf.ref(), note="no operating cash burn"))
    else:
        op = burning(-ocf.value, dict(ocf=ocf.ref()))

    if ocf is None:
        fcf = RiskState("UNKNOWN", None, base, [f"{OCF} TTM ({r_o})"])
    elif capex is None:
        if ocf.value < 0 and op.status == "TRIGGERED":
            # capex >= 0, so free-cash-flow burn is at least the operating burn
            fcf = RiskState("TRIGGERED", op.value, dict(
                base, ocf=ocf.ref(), note="capex missing: runway is AT MOST this many months"),
                [f"{CAPEX} TTM ({r_c})"])
        else:
            fcf = RiskState("UNKNOWN", None, dict(base, ocf=ocf.ref()), [f"{CAPEX} TTM ({r_c})"])
    else:
        f = ocf.value - capex.value
        extra = dict(ocf=ocf.ref(), capex=capex.ref(), ttm_fcf=f)
        fcf = (RiskState("CLEARED", None, dict(base, **extra, note="no free-cash-flow burn"))
               if f >= 0 else burning(-f, extra))
    return dict(operating=op, fcf=fcf)


def total_debt(fs):
    """Interest-bearing debt with a strict hierarchy (no double counting).
    Base: LongTermDebt (assumed to include current maturities); else
    LongTermDebtNoncurrent + current (DebtCurrent, else LongTermDebtCurrent).
    Then ShortTermBorrowings (not when DebtCurrent was used: it already includes them),
    and finance leases. Returns (amount|None, complete, info)."""
    parts, unreported, flags = [], [], []
    base, base_complete, via_debt_current = None, False, False
    ltd, _ = fs.instant("LongTermDebt")
    if ltd is not None:
        base, base_complete = ltd.value, True
        parts.append(ltd.ref()); flags.append("ASSUMES_LONGTERMDEBT_INCLUDES_CURRENT_MATURITIES")
    else:
        nc, _ = fs.instant("LongTermDebtNoncurrent")
        dc, _ = fs.instant("DebtCurrent")
        cur = dc
        if cur is None:
            cur, _ = fs.instant("LongTermDebtCurrent")
        via_debt_current = dc is not None
        known = [f for f in (nc, cur) if f is not None]
        if known:
            base = sum(f.value for f in known)
            parts += [f.ref() for f in known]
            base_complete = nc is not None and cur is not None
            if not base_complete:
                unreported.append("LongTermDebtNoncurrent" if nc is None else "current debt")
    if base is None:
        return None, False, dict(parts=[], unreported=["LongTermDebt / LongTermDebtNoncurrent / "
                                                       "DebtCurrent (all absent)"], flags=[])
    total = base
    minor = [("FinanceLeaseLiabilityCurrent",), ("FinanceLeaseLiabilityNoncurrent",)]
    if not via_debt_current:
        minor.insert(0, ("ShortTermBorrowings",))
    minor_missing = []
    for (tag,) in minor:
        f, _ = fs.instant(tag)
        if f is None:
            minor_missing.append(tag)
        else:
            total += f.value; parts.append(f.ref())
    unreported += minor_missing
    complete = base_complete and (not minor_missing or not STRICT_MINOR_DEBT_COMPONENTS)
    return total, complete, dict(parts=parts, unreported=unreported, flags=flags)


def net_debt(fs):
    """Net debt = interest-bearing debt - unrestricted cash (client basis); a liquidity-
    inclusive figure is reported as a secondary value. A reported but incomplete debt
    total is a LOWER BOUND: it may TRIGGER but can never CLEAR (flag INCOMPLETE_COMPONENTS).
    Trigger rule (developer-chosen, needs client sign-off): net debt above cash."""
    debt, complete, info = total_debt(fs)
    if debt is None:
        return RiskState("UNKNOWN", None, _ev(fs), info["unreported"])
    cash, why = fs.instant("CashAndCashEquivalentsAtCarryingValue")
    ev = _ev(fs, total_debt=debt, debt_complete=complete, debt_inputs=info["parts"],
             debt_unreported=info["unreported"], cash_basis="unrestricted_cash",
             flags=list(info["flags"]))
    if cash is None:
        return RiskState("UNKNOWN", None, ev, [f"CashAndCashEquivalentsAtCarryingValue ({why})"])
    liq, lev = liquidity(fs)
    nd = debt - cash.value
    ev.update(cash=cash.ref(), net_debt_liquidity_basis=(debt - liq) if liq is not None else None)
    if not complete:
        ev["flags"].append("INCOMPLETE_COMPONENTS")
    if nd > cash.value * THRESHOLDS["net_debt_over_liquidity"]:
        return RiskState("TRIGGERED", nd, ev)
    if complete:
        return RiskState("CLEARED", nd, ev)
    return RiskState("UNKNOWN", nd, ev, [f"debt components not all reported: {info['unreported']}"])


def _pair(fs, years):
    """Latest (current, prior) basic-share points from ONE filing, same duration class,
    `years` apart. One filing restates its own comparatives (splits), so the basis matches.
    Multi-year horizons use annual points only."""
    pts = []
    for f in fs.rows:
        if f.tag == BASIC and f.period_start is not None:
            c = _cls((f.period_end - f.period_start).days + 1)
            if c and (years == 1 or c == "annual"):
                pts.append((c, f))
    best = None
    for c, p in pts:
        for c2, q in pts:
            if (q is not p and q.accession == p.accession and c2 == c
                    and abs((p.period_end - q.period_end).days - 365 * years) <= 8 + 3 * years):
                key = (p.period_end, p.filed_at, p.accession or "")
                if best is None or key > best[0]:
                    best = (key, p, q)
    return None if best is None else (best[1], best[2])


def dilution(fs, years):
    """1-year: change in basic weighted-average shares; >10% is a WATCH band, never a trigger.
    Multi-year: annualized (S_last/S_first)^(1/T)-1; >5% WATCH, >10% TRIGGERED/HIGH,
    >20% TRIGGERED/SEVERE. Share-count ratio >=1.5x either way -> UNKNOWN + VERIFY.
    Current (1-year) data older than 150 days carries a stale warning, older than 200 is UNKNOWN."""
    pair = _pair(fs, years)
    if pair is None:
        return RiskState("UNKNOWN", None, _ev(fs, horizon_years=years),
                         [f"{BASIC}: {years}-year pair from one filing"])
    cur, pri = pair
    age = (fs.asof - cur.period_end).days
    ev = _ev(fs, latest=cur.ref(), prior=pri.ref(), horizon_years=years, share_basis="basic_weighted_average",
             source_accession=cur.accession, data_age_days=age, flags=[])
    if (years == 1 and age > THRESHOLDS["share_stale_days"]) or age > THRESHOLDS["share_history_max_days"]:
        return RiskState("UNKNOWN", None, ev, [f"{BASIC} (stale, {age} days)"])
    if years == 1 and age > THRESHOLDS["share_current_days"]:
        ev["flags"].append("SHARE_DATA_STALE_WARNING")
    if cur.value <= 0 or pri.value <= 0:
        return RiskState("UNKNOWN", None, ev, ["non-positive share count"])
    ratio = cur.value / pri.value
    ev["ratio"] = ratio
    lim = THRESHOLDS["split_like_ratio"]
    if ratio >= lim or ratio <= 1 / lim:
        ev["flags"].append("SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION")
        return RiskState("UNKNOWN", ratio - 1, ev, ["share-count discontinuity: split, merger or class change?"], "VERIFY")
    change = ratio - 1
    ev["change"] = change
    if years == 1:
        return RiskState("CLEARED", change, ev, [], "WATCH" if change > THRESHOLDS["dilution_1y"] else "NONE")
    ann = ratio ** (1.0 / years) - 1
    ev["annualized"] = ann
    if ann > THRESHOLDS["dilution_annual_severe"]:
        return RiskState("TRIGGERED", ann, ev, [], "SEVERE")
    if ann > THRESHOLDS["dilution_annual_trigger"]:
        return RiskState("TRIGGERED", ann, ev, [], "HIGH")
    return RiskState("CLEARED", ann, ev, [], "WATCH" if ann > THRESHOLDS["dilution_annual_watch"] else "NONE")


def dilution_assessment(fs):
    """Overall dilution: the status comes from the annualized multi-year test (3 years, else 2).
    A 1-year WATCH never escalates it; if the multi-year test cannot be computed the overall
    result stays UNKNOWN but carries the WATCH. A discontinuity anywhere -> UNKNOWN + VERIFY."""
    d1, d2, d3 = dilution(fs, 1), dilution(fs, 2), dilution(fs, 3)
    multi = d3 if d3.status != "UNKNOWN" or d3.band == "VERIFY" else d2
    if multi.status == "UNKNOWN" and multi.band != "VERIFY" and d2.band == "VERIFY":
        multi = d2
    ev = _ev(fs, dilution_1y=d1.value, dilution_2y=d2.value, dilution_3y=d3.value,
             annualized_dilution=multi.value if multi.status != "UNKNOWN" else None,
             measurement_period_years=multi.evidence.get("horizon_years") if multi.status != "UNKNOWN" else None,
             share_basis="basic_weighted_average",
             source_accession=(multi.evidence if multi.status != "UNKNOWN" else d1.evidence).get("source_accession"),
             flags=sorted(set(d1.evidence.get("flags", []) + multi.evidence.get("flags", []))))
    if "VERIFY" in (d1.band, multi.band):
        ev["flags"] = sorted(set(ev["flags"] + ["SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION"]))
        return RiskState("UNKNOWN", None, ev, ["share-count discontinuity"], "VERIFY")
    band = multi.band if multi.status != "UNKNOWN" else "NONE"
    if d1.band == "WATCH" and band == "NONE":
        band = "WATCH"
    if multi.status == "UNKNOWN":
        return RiskState("UNKNOWN", None, ev, multi.missing_inputs, d1.band if d1.band == "WATCH" else "NONE")
    return RiskState(multi.status, multi.value, ev, [], band)


def post_filing_issuance(fs):
    """Cover-page share count vs latest balance-sheet count. >10% -> CLEARED + WATCH (a
    warning, never a trigger). Ratio >=1.5x either way -> UNKNOWN + VERIFY."""
    cover, _ = fs.instant("EntityCommonStockSharesOutstanding")
    bs, _ = fs.instant("CommonStockSharesOutstanding")
    if cover is None or bs is None:
        miss = [t for t, f in (("EntityCommonStockSharesOutstanding", cover),
                               ("CommonStockSharesOutstanding", bs)) if f is None]
        return RiskState("UNKNOWN", None, _ev(fs), [f"{t} (absent or stale)" for t in miss])
    ev = _ev(fs, cover=cover.ref(), balance_sheet=bs.ref(), flags=[])
    if cover.period_end <= bs.period_end or bs.value <= 0:
        return RiskState("UNKNOWN", None, ev, ["cover count is not later than the balance sheet"])
    ratio = cover.value / bs.value
    ev["ratio"] = ratio
    lim = THRESHOLDS["split_like_ratio"]
    if ratio >= lim or ratio <= 1 / lim:
        ev["flags"].append("SHARE_DISCONTINUITY_QUARANTINE_FOR_VERIFICATION")
        return RiskState("UNKNOWN", ratio - 1, ev, ["cannot tell a split from a major issuance"], "VERIFY")
    return RiskState("CLEARED", ratio - 1, ev, [],
                     "WATCH" if ratio - 1 > THRESHOLDS["post_filing_issuance"] else "NONE")


def financing_dependency(fs):
    """Dollar position first: trailing-12-month free-cash-flow shortfall (a proxy, NOT a
    forecast) + debt due in 12 months, against unrestricted liquidity. The ratio is only
    computed when liquidity >= $1M (a validity floor, not a safety level). Suppressing the
    ratio never suppresses an established shortfall: needs above liquidity TRIGGER anyway.
    Partial needs are a lower bound: they can trigger, never clear."""
    liq, lev = liquidity(fs)
    ocf, r_o, p_o, capex, r_c, p_c = _flows(fs)
    due = current_debt_12m(fs)
    ev = _ev(fs, overlaps_with=["debt_maturity_12m", "cash_runway"],
             shortfall_basis="trailing_12m_proxy", flags=[])
    if liq is None:
        return RiskState("UNKNOWN", None, ev, lev["missing"])
    miss = []
    if ocf is None:
        miss.append(f"{OCF} TTM ({r_o})")
    if "due" not in due.evidence:
        miss.append("debt due in 12 months")
    if miss:
        ev.update(liquidity=liq)
        return RiskState("UNKNOWN", None, ev, miss + due.missing_inputs)
    complete = bool(due.evidence["due_complete"])
    if capex is None:
        shortfall, complete = max(0.0, -ocf.value), False
        miss.append(f"{CAPEX} TTM ({r_c})")
    else:
        shortfall = max(0.0, capex.value - ocf.value)
    needs = shortfall + due.evidence["due"]
    ev.update(liquidity=liq, fcf_shortfall=shortfall, debt_due_12m=due.evidence["due"],
              debt_due_complete=bool(due.evidence["due_complete"]), cash_needs=needs,
              liquidity_inputs=lev["parts"], flags=list(lev["flags"]), ratio=None)
    unknown_why = miss + due.missing_inputs
    if liq < THRESHOLDS["min_liquidity_usd"]:
        ev["flags"].append("LOW_LIQUIDITY_DENOMINATOR")
        if needs > liq and needs > 0:
            return RiskState("TRIGGERED", None, ev)
        return RiskState("UNKNOWN", None, ev, unknown_why or ["liquidity below ratio-validity floor"])
    ratio = needs / liq
    ev["ratio"] = ratio
    if ratio > THRESHOLDS["financing_dependency"]:
        return RiskState("TRIGGERED", ratio, ev)
    if complete:
        return RiskState("CLEARED", ratio, ev)
    return RiskState("UNKNOWN", ratio, ev, unknown_why)
