import re, json, statistics
from datetime import date, timedelta
from dataclasses import dataclass, field, asdict
from asymx import store, quarterly
from asymx.ingest.prices import twelvedata_eod, tiingo_eod

POLICY = "universe-v1.4"
SHELL_SIC = {"6770"}
FUND_SIC = {"6726", "6732", "6722"}
REIT_SIC = {"6738", "6798"}
FINANCIAL_ADJACENT_SIC = {"6799"}   # infrastructure / investment capital
FUND_FORMS = {"N-CSR", "N-PORT", "N-1", "N-2", "N-3", "N-CEN"}
ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-KT/A"}
OFFERING_FORMS = {"424B2", "424B3", "424B5", "424B7", "S-3", "S-3ASR"}
PREF_RE = re.compile(r"[-.](P|PR|PRA|PRB|PRC|WT|WS|U|RT|UN)$")
ENTRY = dict(price=2.25, cap_lo=110e6, cap_hi=19e9)
RETAIN = dict(price=1.75, cap_lo=90e6, cap_hi=22e9)

_QUOTA_HINTS = ("quota", "limit", "credits", "exceeded", "too many", "plan", "run out")
NON_COMMON_HINTS = ("etf", "etn", "fund", "preferred", "warrant", "unit",
                    "depositary", "note", "trust")
A_STAGES = {"security_type", "sic", "entity", "filings"}
B_STAGES = {"fundamentals"}
MAX_BAR_AGE_DAYS = 7

# Security/issuer type essentially never changes -> recheck quarterly.
PERMANENT_REASONS = {
    "FOREIGN_PRIVATE_ISSUER", "FUND_OR_CEF", "FUND_SIC", "BLANK_CHECK",
    "PREFERRED_WARRANT_UNIT", "NOT_OPERATING", "ETF",
    "REIT_LP_SPECIALIST_ROUTED", "VENDOR_SECURITY_TYPE_MISMATCH", "NON_USD_CURRENCY",
    "FINANCIAL_SECTOR_ROUTED",
}
# Market conditions and accumulating history genuinely move -> recheck monthly.
MUTABLE_REASONS = {
    "ILLIQUID", "MARKET_CAP_OUT_OF_RANGE", "BELOW_PRICE_FLOOR",
    "INSUFFICIENT_QUARTER_HISTORY", "INSUFFICIENT_POSITIVE_REVENUE",
    "DELINQUENT_FILER", "FELL_BELOW_RETENTION_FLOOR",
}


def review_days(status, reason_code):
    """INDETERMINATE is retryable, never a rejection. Permanent type -> 90d."""
    if status in ("INDETERMINATE", "QUARANTINED", "PENDING_RETRY"):
        return 1
    if status == "QUALIFIED":
        return 30
    if reason_code in PERMANENT_REASONS:
        return 90
    if reason_code in MUTABLE_REASONS:
        return 30
    return 30


@dataclass
class QualificationResult:
    cik: str; as_of: str; policy_version: str = POLICY
    status: str = "INDETERMINATE"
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
    recent = sub.get("filings", {}).get("recent", {})
    forms = recent.get("form") or recent.get("forms") or []
    if forms and isinstance(forms[0], dict):
        return [(f.get("form", ""), f.get("filingDate") or f.get("filed") or "") for f in forms]
    dates = recent.get("filingDate") or recent.get("filingDates") or []
    return [(f, dates[i] if i < len(dates) else "") for i, f in enumerate(forms)]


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

    name_hit = any(w in (name or "").upper() for w in ("PARTNERS", "L.P.", "ROYALTY", "TRUST"))
    financial = bool(sic) and ("6000" <= sic <= "6499" or sic in FINANCIAL_ADJACENT_SIC)
    if sic in REIT_SIC or (name_hit and not financial):
        fatal = fatal or ("INELIGIBLE", "REIT_LP_SPECIALIST_ROUTED", "security_type")
        warn.append("SPECIALIST_MODEL_REQUIRED")

    fl.append(_f("blank_check_sic", sic not in SHELL_SIC, sic,
                 **({} if sic not in SHELL_SIC else {"reason_code": "EXCLUDED_BLANK_CHECK"})))
    if sic in SHELL_SIC:
        fatal = fatal or ("INELIGIBLE", "BLANK_CHECK", "sic")

    # Financial-sector exclusion (policy universe-v1.4): SIC 6000-6499 — banks, lenders,
    # brokers, insurers. Single-tag revenue-based qualification does not apply to financials.
    # Reuses the `financial` range already computed above.
    fl.append(_f("financial_sector_sic", not financial, sic))
    if financial:
        fatal = fatal or ("INELIGIBLE", "FINANCIAL_SECTOR_ROUTED", "sic")

    fl.append(_f("operating_entity", sub.get("entityType") == "operating", sub.get("entityType")))
    if sub.get("entityType") != "operating":
        fatal = fatal or ("INELIGIBLE", "NOT_OPERATING", "entity")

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

    off12 = sum(1 for f, d in filings
                if f in OFFERING_FORMS and d and (today - _pd(d)).days <= 365)
    atm = any(f == "424B5" and d and (today - _pd(d)).days <= 365 for f, d in filings)
    if off12 >= 2: warn.append("MULTIPLE_OFFERINGS_12M")
    if atm: warn.append("POSSIBLE_ATM_PROGRAM")

    return fl, warn, fatal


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


SYMBOL_CANDIDATES = lambda t: [t, t.replace(".", "-"), t.replace("-", ".")]


def _normalize_tiingo(rows):
    out = []
    for x in rows or []:
        try:
            out.append({"datetime": str(x.get("date", ""))[:10],
                        "close": x.get("close"), "volume": x.get("volume", 0)})
        except Exception:
            continue
    out = [r for r in out if r["datetime"] and r["close"] is not None]
    out.sort(key=lambda r: r["datetime"], reverse=True)
    return out


def resolve_prices(ticker):
    from asymx.ingest.prices import twelvedata_call
    for cand in SYMBOL_CANDIDATES(ticker):
        rows, msg, meta = twelvedata_call(cand)
        if rows:
            m = dict(meta or {})
            m["_provider"] = "twelvedata"; m["_vendor_symbol"] = cand
            m.setdefault("adjustment_status", "unadjusted")
            return rows, cand, "twelvedata", m
        if any(h in (msg or "").lower() for h in _QUOTA_HINTS):
            break
    for cand in SYMBOL_CANDIDATES(ticker):
        try:
            raw = tiingo_eod(cand, (date.today() - timedelta(days=400)).isoformat())
        except Exception:
            continue
        rows = _normalize_tiingo(raw)
        if rows:
            return rows, cand, "tiingo", {"_provider": "tiingo", "_vendor_symbol": cand,
                                         "adjustment_status": "unadjusted"}
    return None, None, None, {}


def stage_c(rows, shares, active, meta=None, expected_exchange=None):
    fl, warn, fatal = [], [], None
    meta = meta or {}
    if not rows:
        return fl, warn, ("INDETERMINATE", "PRICE_DATA_UNAVAILABLE", "market_data"), {}

    cur = (meta.get("currency") or "").upper()
    itype = meta.get("type") or ""
    vex = meta.get("exchange") or ""
    provider = meta.get("_provider") or "unknown"
    fl.append(_f("vendor_instrument", True,
                 {"provider": provider, "vendor_symbol": meta.get("_vendor_symbol"),
                  "currency": cur or None, "type": itype or None, "exchange": vex or None,
                  "adjustment_status": meta.get("adjustment_status", "unknown")}))
    if provider == "tiingo":
        warn.append("FALLBACK_PROVIDER_UNCROSSCHECKED")
    if cur and cur != "USD":
        fatal = ("QUARANTINED", "NON_USD_CURRENCY", "market_data")
    if itype and any(h in itype.lower() for h in NON_COMMON_HINTS):
        fatal = fatal or ("INELIGIBLE", "VENDOR_SECURITY_TYPE_MISMATCH", "market_data")
    if expected_exchange and vex and vex.upper() != str(expected_exchange).upper():
        warn.append("EXCHANGE_MISMATCH")

    latest = str(rows[0].get("datetime", ""))[:10]
    if latest:
        try:
            bar_age = (date.today() - _pd(latest)).days
            fl.append(_f("price_freshness", bar_age <= MAX_BAR_AGE_DAYS, latest,
                         age_days=bar_age))
            if bar_age > MAX_BAR_AGE_DAYS:
                fatal = fatal or ("INDETERMINATE", "STALE_PRICE", "market_data")
        except Exception:
            pass

    if fatal:
        return fl, warn, fatal, {}

    win = rows[:60]
    dv = [float(r["close"]) * float(r["volume"]) for r in win
          if float(r.get("volume", 0) or 0) > 0 and float(r["close"]) > 0]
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
    """EARLIEST stage wins — permanent ineligibility is never masked by a transient
    price failure."""
    fl = a[0] + b[0] + c[0]; warn = a[1] + b[1] + c[1]
    fatal = a[2] or b[2] or c[2]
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


def summarize_decisions(rows):
    total = sum(n for _, _, _, n in rows)
    by_status, exited_a, exited_b = {}, 0, 0
    no_data = partial = qualified = retention = short_history = 0
    for status, stage, reason, n in rows:
        by_status[status] = by_status.get(status, 0) + n
        if stage == "retention":
            retention += n; continue
        if status == "QUALIFIED":
            qualified += n
        if stage in A_STAGES:
            exited_a += n
        elif stage in B_STAGES:
            exited_b += n
        if reason == "PRICE_DATA_UNAVAILABLE":
            no_data += n
        elif reason == "INSUFFICIENT_PRICE_HISTORY":
            partial += n
        if reason == "INSUFFICIENT_QUARTER_HISTORY":
            short_history += n
    funnel_total = total - retention
    entered_c = funnel_total - exited_a - exited_b
    resolved = entered_c - no_data
    evaluable = resolved - partial
    indet = by_status.get("INDETERMINATE", 0)
    return {
        "total_logged": total, "by_status": by_status,
        "funnel": {"entered_a": funnel_total, "exited_a": exited_a, "exited_b": exited_b,
                   "entered_c": entered_c, "qualified": qualified,
                   "retention_demotions": retention},
        "stage_c": {"no_data": no_data, "partial_history": partial,
                    "symbols_resolved": resolved, "fully_evaluable": evaluable,
                    "resolution_rate": round(resolved / entered_c, 3) if entered_c else None,
                    "evaluable_rate": round(evaluable / entered_c, 3) if entered_c else None},
        "overall_determinacy": round((total - indet) / total, 3) if total else None,
        "indeterminate_pct": round(100 * indet / total, 1) if total else None,
        "short_history_new_listings": short_history,
    }


def coverage_report(dsn, as_of):
    with store.conn(dsn) as c:
        rows = c.execute("""SELECT status, COALESCE(stage,'') stage,
                                   COALESCE(reason_code,'') reason_code, COUNT(*) n
                            FROM qualification_log WHERE as_of=%s
                            GROUP BY status, stage, reason_code""", (as_of,)).fetchall()
    return summarize_decisions([(r["status"], r["stage"], r["reason_code"], r["n"])
                                for r in rows])