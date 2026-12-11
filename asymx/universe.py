import re, json, statistics
from datetime import date, timedelta
from dataclasses import dataclass, field, asdict
from asymx import store, quarterly
from asymx.ingest.prices import twelvedata_eod, tiingo_eod

POLICY = "universe-v1.1"
SHELL_SIC = {"6770"}
FUND_SIC = {"6726", "6798", "6732", "6722"}
REIT_SIC = {"6738"}
FUND_FORMS = {"N-CSR", "N-PORT", "N-1", "N-2", "N-3", "N-CEN"}
ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-KT/A"}
OFFERING_FORMS = {"424B2", "424B3", "424B5", "424B7", "S-3", "S-3ASR"}
PREF_RE = re.compile(r"[-.](P|PR|PRA|PRB|PRC|WT|WS|U|RT|UN)$")
ENTRY = dict(price=2.25, cap_lo=110e6, cap_hi=19e9)
RETAIN = dict(price=1.75, cap_lo=90e6, cap_hi=22e9)

# Provider messages that mean "stop trying", not "try another symbol format".
_QUOTA_HINTS = ("quota", "limit", "credits", "exceeded", "too many", "plan", "run out")


@dataclass
class QualificationResult:
    cik: str; as_of: str; policy_version: str = POLICY
    status: str = "INDETERMINATE"   # QUALIFIED|INELIGIBLE|INDETERMINATE|QUARANTINED|PENDING_RETRY
    qualified: bool = False
    reason_code: str = ""
    stage: str = ""
    retryable: bool = False
    filters: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    data_quality_score: float = 1.0
    def record(self):
        return asdict(self)


def _f(name, passed, value=None, **kw):
    return dict(name=name, passed=bool(passed), value=value, **kw)


def _pd(s):
    y, m, d = map(int, str(s)[:10].split("-")); return date(y, m, d)


def _filings(sub):
    """REAL SEC shape: filings.recent.form = ['10-K','8-K',...] (SINGULAR 'form'),
    parallel to filings.recent.filingDate. Also accepts 'forms' and list-of-dicts
    (test fixtures). Returns [(form, date), ...] newest-first."""
    recent = sub.get("filings", {}).get("recent", {})
    forms = recent.get("form") or recent.get("forms") or []
    if forms and isinstance(forms[0], dict):
        return [(f.get("form", ""), f.get("filingDate") or f.get("filed") or "") for f in forms]
    dates = recent.get("filingDate") or recent.get("filingDates") or []
    return [(f, dates[i] if i < len(dates) else "") for i, f in enumerate(forms)]


# ---- Stage A: cheap metadata (SEC submissions, no price credits) ----
def stage_a(sub, ticker, sic, name, today):
    fl, warn, fatal = [], [], None
    filings = _filings(sub)
    forms = {f for f, _ in filings}
    sic = str(sic) if sic is not None else ""

    fl.append(_f("exchange_eligibility", True, sub.get("exchanges", ["?"])))

    if sub.get("entityType") == "etf":
        fatal = ("INELIGIBLE", "ETF", "security_type")
    elif forms & FUND_FORMS:
        fatal = ("INELIGIBLE", "FUND_OR_CEF", "security_type")
    elif "20-F" in forms or ("6-K" in forms and "10-K" not in forms):
        fatal = ("INELIGIBLE", "FOREIGN_PRIVATE_ISSUER", "security_type")
    elif sic in FUND_SIC:
        fatal = ("INELIGIBLE", "FUND_SIC", "security_type")
    elif PREF_RE.search(ticker or ""):
        fatal = ("INELIGIBLE", "PREFERRED_WARRANT_UNIT", "security_type")
    fl.append(_f("security_type", fatal is None, sub.get("entityType")))

    if sic in REIT_SIC or any(w in (name or "").upper()
                              for w in ("PARTNERS", "L.P.", "ROYALTY", "TRUST")):
        fatal = fatal or ("INELIGIBLE", "REIT_LP_SPECIALIST_ROUTED", "security_type")
        warn.append("SPECIALIST_MODEL_REQUIRED")

    fl.append(_f("blank_check_sic", sic not in SHELL_SIC, sic,
                 **({} if sic not in SHELL_SIC else {"reason_code": "EXCLUDED_BLANK_CHECK"})))
    if sic in SHELL_SIC:
        fatal = fatal or ("INELIGIBLE", "BLANK_CHECK", "sic")

    fl.append(_f("operating_entity", sub.get("entityType") == "operating", sub.get("entityType")))
    if sub.get("entityType") != "operating":
        fatal = fatal or ("INELIGIBLE", "NOT_OPERATING", "entity")

    # First annual filing in SEC order (newest-first) = latest 10-K.
    latest_annual = next((d for f, d in filings if f in ANNUAL_FORMS and d), None)
    age = (today - _pd(latest_annual)).days if latest_annual else 9999
    recent_nt = any(f.startswith("NT 10") and d and (today - _pd(d)).days <= 365
                    for f, d in filings)
    filing_status = "timely"
    if age > 500:
        filing_status = "currently_overdue"
        fatal = fatal or ("INELIGIBLE", "DELINQUENT_FILER", "filings")
    elif recent_nt:
        filing_status = "extension_pending"
        warn.append("LATE_FILING_EXTENSION")
    fl.append(_f("filing_timeliness", filing_status == "timely", filing_status,
                 latest_10k_age_days=age))

    # Count EVERY offering filing in 12 months (not one per form type).
    off12 = sum(1 for f, d in filings
                if f in OFFERING_FORMS and d and (today - _pd(d)).days <= 365)
    atm = any(f == "424B5" and d and (today - _pd(d)).days <= 365 for f, d in filings)
    if off12 >= 2: warn.append("MULTIPLE_OFFERINGS_12M")
    if atm: warn.append("POSSIBLE_ATM_PROGRAM")

    return fl, warn, fatal


# ---- Stage B: cached SEC fundamentals (companyfacts, no price credits) ----
def stage_b(cf, today):
    fl, warn, fatal = [], [], None
    series = quarterly.quarterly_series(cf)
    status, start, seg = quarterly.continuity(series)
    reported, positive = quarterly.counts(series, seg, start)
    fl.append(_f("operating_quarters", reported >= 8, reported,
                 positive_revenue_quarters=positive, continuity=status))
    fl.append(_f("positive_revenue_policy", positive >= 8, positive))
    if reported < 8:
        fatal = ("INELIGIBLE", "INSUFFICIENT_QUARTER_HISTORY", "fundamentals")
    elif positive < 8:
        fatal = ("INELIGIBLE", "INSUFFICIENT_POSITIVE_REVENUE", "fundamentals")
    sh = shares_resolution(cf, today)
    fl.append(_f("shares_resolution", sh["value"] is not None, sh["value"],
                 shares_as_of=sh["as_of"], share_concept=sh["concept"],
                 share_confidence=sh["confidence"]))
    if sh["value"] is None:
        fatal = fatal or ("INDETERMINATE", "SHARES_UNRESOLVED", "fundamentals")
    if sh["confidence"] == "low": warn.append("STALE_SHARE_COUNT")
    if sh["class_coverage"] == "dimensioned_present": warn.append("MULTIPLE_SHARE_CLASSES")
    return fl, warn, fatal, dict(series=series, seg=seg, start=start, status=status, shares=sh)


def shares_resolution(cf, today):
    out = dict(value=None, as_of=None, concept=None, confidence="none", class_coverage="single")
    for ns, tag, concept in (("dei", "EntityCommonStockSharesOutstanding", "cover_page"),
                             ("us-gaap", "CommonStockSharesOutstanding", "period_end")):
        entries = [e for u in cf.get("facts", {}).get(ns, {}).get(tag, {}).get("units", {}).values()
                   for e in u]
        dim = any(e.get("dim") for e in entries)
        clean = [e for e in entries if not e.get("dim") and "end" in e]
        if clean:
            e = max(clean, key=lambda x: x["end"])
            age = (today - _pd(e["end"])).days
            out = dict(value=float(e["val"]), as_of=e["end"], concept=concept,
                       confidence="high" if age <= 150 else "low",
                       class_coverage="dimensioned_present" if dim else "single")
            return out
    return out


# ---- Stage C: quota-limited market data ----
SYMBOL_CANDIDATES = lambda t: [t, t.replace(".", "-"), t.replace("-", ".")]


def resolve_prices(ticker):
    """Try symbol formats, but STOP immediately if the provider reports quota/rate limit.
    Retrying other formats against an exhausted quota burns credits and wall-clock time
    for nothing — that is what produced 264 PRICE_DATA_UNAVAILABLE in one run."""
    from asymx.ingest.prices import twelvedata_call
    for cand in SYMBOL_CANDIDATES(ticker):
        rows, msg = twelvedata_call(cand)
        if rows:
            return rows, cand, "twelvedata"
        if any(h in (msg or "").lower() for h in _QUOTA_HINTS):
            break
    for cand in SYMBOL_CANDIDATES(ticker):
        try:
            rows = tiingo_eod(cand, (date.today() - timedelta(days=400)).isoformat())
            if rows:
                return rows, cand, "tiingo"
        except Exception:
            continue
    return None, None, None


def stage_c(rows, shares, active):
    fl, warn, fatal = [], [], None
    if not rows:
        return fl, warn, ("INDETERMINATE", "PRICE_DATA_UNAVAILABLE", "market_data"), {}
    win = rows[:60]
    dv = [float(r["close"]) * float(r["volume"]) for r in win
          if float(r.get("volume", 0)) > 0 and float(r["close"]) > 0]
    valid = len(dv)
    if valid < 40:
        return fl, warn, ("INDETERMINATE", "INSUFFICIENT_PRICE_HISTORY", "market_data"), {}
    med, mean = statistics.median(dv), statistics.mean(dv)
    zero_pct = round(100 * (len(win) - valid) / len(win), 1)
    maxc = round(max(dv) / sum(dv), 3) if sum(dv) else 1.0
    fl.append(_f("median_dollar_volume_60d", med >= 1e6, round(med),
                 mean_dollar_volume_60d=round(mean), valid_sessions=valid,
                 zero_volume_pct=zero_pct, max_single_day_contribution=maxc))
    if med < 1e6:
        fatal = ("INELIGIBLE", "ILLIQUID", "market_data")
    closes = [float(r["close"]) for r in rows[:20] if float(r["close"]) > 0]
    pmed = statistics.median(closes) if closes else 0
    thr = RETAIN["price"] if active else ENTRY["price"]
    fl.append(_f("price_floor_20d_median", pmed > thr, round(pmed, 2), threshold=thr))
    if pmed <= thr:
        fatal = fatal or ("INELIGIBLE", "BELOW_PRICE_FLOOR", "market_data")
    cap = pmed * shares["value"] if shares["value"] else None
    b = RETAIN if active else ENTRY
    ok = cap is not None and b["cap_lo"] <= cap <= b["cap_hi"]
    fl.append(_f("market_cap", ok, cap, shares_as_of=shares["as_of"],
                 share_confidence=shares["confidence"]))
    if not ok:
        fatal = fatal or ("INELIGIBLE", "MARKET_CAP_OUT_OF_RANGE", "market_data")
    return fl, warn, fatal, dict(median_dv=med, price=pmed, cap=cap)


def assemble(cik, today, a, b, c):
    fl = a[0] + b[0] + c[0]; warn = a[1] + b[1] + c[1]
    fatal = c[2] or b[2] or a[2]
    status = "QUALIFIED" if fatal is None else fatal[0]
    dq = max(0.0, 1.0 - 0.05 * len(warn)
             - (0.1 if any(x.get("share_confidence") == "low" for x in fl) else 0.0))
    return QualificationResult(cik=cik, as_of=today.isoformat(), status=status,
        qualified=(status == "QUALIFIED"), reason_code=fatal[1] if fatal else "",
        stage=fatal[2] if fatal else "", retryable=(status == "INDETERMINATE"),
        filters=fl, warnings=warn, data_quality_score=round(dq, 2))


def persist(dsn, res):
    r = res.record()
    with store.conn(dsn) as c:
        c.execute("""INSERT INTO qualification_log(cik,as_of,policy_version,status,reason_code,
                     stage,retryable,filters,warnings,data_quality_score)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (r["cik"], r["as_of"], r["policy_version"], r["status"], r["reason_code"],
                   r["stage"], r["retryable"], json.dumps(r["filters"]),
                   json.dumps(r["warnings"]), r["data_quality_score"]))
        c.commit()


def coverage_report(dsn, as_of):
    with store.conn(dsn) as c:
        rows = c.execute("""SELECT status, COUNT(*) n FROM qualification_log
                            WHERE as_of=%s GROUP BY status""", (as_of,)).fetchall()
    d = {r["status"]: r["n"] for r in rows}
    tot = sum(d.values()) or 1
    indet = d.get("INDETERMINATE", 0)
    return dict(total=tot, by_status=d,
                price_coverage=round(1 - indet / tot, 3),
                indeterminate_pct=round(100 * indet / tot, 1))
