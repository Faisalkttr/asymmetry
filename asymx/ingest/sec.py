import time, requests, re
from datetime import date

_PLACEHOLDER_LOCAL = {"you", "your", "placeholder", "todo", "fixme", "changeme", "admin"}
_PLACEHOLDER_DOMAIN = {"yourdomain.com", "placeholder.com", "changeme.com", "todo.com"}

# company.idx is published for recent dates where master.idx is absent.
INDEX_PATTERNS = ("company.{d}.idx", "master.{d}.idx", "form.{d}.idx")

_D8 = re.compile(r"^\d{8}$")
_DISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# fixed-width tail: CIK, YYYYMMDD, path — unambiguous, so anchor from the right
_TAIL = re.compile(r"\s(\d{1,10})\s+(\d{8})\s+(edgar/\S+)\s*$")
_NAME_COL, _FORM_COL = 62, 79

TAGS = [
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
    "RevenueRemainingPerformanceObligation",
    "ContractWithCustomerLiabilityCurrent",
    "ContractWithCustomerLiabilityNoncurrent",
    "GrossProfit", "OperatingIncomeLoss", "NetIncomeLoss",
    "ResearchAndDevelopmentExpense", "ShareBasedCompensation",
    "SellingGeneralAndAdministrativeExpense",
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInInvestingActivities",
    "NetCashProvidedByUsedInFinancingActivities",
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "DepreciationDepletionAndAmortization",
    "CashAndCashEquivalentsAtCarryingValue",
    "LongTermDebtNoncurrent", "LongTermDebtCurrent", "DebtCurrent",
    "OperatingLeaseLiability", "InterestExpense",
    "AccountsReceivableNetCurrent", "InventoryNet",
    "AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquity",
    "CommonStockSharesOutstanding",
    "EntityCommonStockSharesOutstanding",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "IncomeTaxExpenseBenefit",
    # --- Survival Risk Engine (Phase 2 Step 3A): 18 tags, see DECISIONS / coverage report ---
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "ShortTermBorrowings", "LongTermDebt",
    "ConvertibleDebt", "ConvertibleNotesPayable",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent",
    "InterestExpenseDebt", "WeightedAverageNumberOfSharesOutstandingBasic",
    # Quality-engine inputs (client decision 16 Dec 2026: option A + one-off exception).
    "CostOfRevenue", "Assets", "AccountsPayableCurrent", "PropertyPlantAndEquipmentNet",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
]
TAGSET = set(TAGS)

# The 18 survival-risk tags are only ever read for the latest few fiscal years, so new
# rows older than this are not ingested (storage cap). Older tags keep full history.
SURVIVAL_TAGS = frozenset({
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "ShortTermBorrowings", "LongTermDebt", "ConvertibleDebt", "ConvertibleNotesPayable",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent", "InterestExpenseDebt",
    "WeightedAverageNumberOfSharesOutstandingBasic",
})
SURVIVAL_RECENT_YEARS = 5
# Quality-engine tags: same 5-year look-back as the survival tags (matches the 5y durability horizon).
QUALITY_TAGS = frozenset({
    "CostOfRevenue", "Assets", "AccountsPayableCurrent", "PropertyPlantAndEquipmentNet",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
})
RECENT_SCOPED_TAGS = SURVIVAL_TAGS | QUALITY_TAGS


def _norm_date(s):
    """SEC index dates are YYYYMMDD; ISO accepted too. Returns ISO or ''."""
    s = (s or "").strip()
    if _D8.match(s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s if _DISO.match(s) else ""


def _parse_idx(text):
    """Handles both real SEC daily-index formats.

    master.idx  : pipe-delimited, CIK first.
    company.idx : fixed-width, Company Name first.
    form.idx    : fixed-width, Form Type first.
    Column order for the fixed-width variants is read from the header, so a long
    company name that overflows its column falls back to fixed offsets.
    Returns (rows, format) with filed normalised to ISO.
    """
    lines = text.splitlines()
    name_first = True
    for l in lines[:15]:
        if "Company Name" in l and "Form Type" in l:
            name_first = l.index("Company Name") < l.index("Form Type")
            break

    rows, fmt = [], None
    for l in lines:
        if l.count("|") == 4:
            p = [x.strip() for x in l.split("|")]
            if p[0].isdigit() and "/" in p[4] and _norm_date(p[3]):
                rows.append(dict(cik=p[0], name=p[1], form=p[2],
                                 filed=_norm_date(p[3]), path=p[4]))
                fmt = "pipe"
            continue
        m = _TAIL.search(l)
        if not m or not m.group(1).isdigit():
            continue
        head = l[:m.start(1)].rstrip()
        parts = re.split(r"\s{2,}", head)
        if len(parts) >= 2:
            form = parts[-1] if name_first else parts[0]
            name = (head[:len(head) - len(form)] if name_first
                    else head[len(form):]).strip()
        else:
            name, form = ((l[0:_NAME_COL].strip(), l[_NAME_COL:_FORM_COL].strip())
                          if name_first else
                          (l[_NAME_COL:_FORM_COL].strip(), l[0:_NAME_COL].strip()))
        rows.append(dict(cik=m.group(1), name=name, form=form,
                         filed=_norm_date(m.group(2)), path=m.group(3)))
        fmt = fmt or "fixed"
    return rows, fmt


class SEC:
    """Fair-access: <=10 req/s aggregate; self-limit 5 req/s."""

    def __init__(self, user_agent: str):
        m = re.search(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", user_agent)
        if not m:
            raise ValueError(f"SEC UA must contain a contact email. Got: {user_agent!r}")
        if m.group(1).lower() in _PLACEHOLDER_LOCAL or m.group(2).lower() in _PLACEHOLDER_DOMAIN:
            raise ValueError(f"SEC UA contains a placeholder email ({m.group(0)}).")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self._last = 0.0

    def _throttle(self):
        w = 0.2 - (time.monotonic() - self._last)
        if w > 0:
            time.sleep(w)

    def _get(self, url):
        self._throttle()
        for attempt in range(4):
            r = self.s.get(url, timeout=60); self._last = time.monotonic()
            if r.status_code in (429, 503):
                time.sleep(2 * (attempt + 1)); self._throttle(); continue
            r.raise_for_status(); return r
        raise RuntimeError(f"SEC retries exhausted: {url}")

    def tickers(self):
        return self._get("https://www.sec.gov/files/company_tickers_exchange.json").json()["data"]

    def submissions(self, cik):
        return self._get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json").json()

    def companyfacts(self, cik):
        return self._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json").json()

    def index_base(self, d: date):
        q = (d.month - 1) // 3 + 1
        return f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{q}/"

    def _probe_one(self, url, d: date):
        info = {"attempted_date": d.isoformat(), "url": url, "http_status": None,
                "content_type": None, "response_bytes": 0, "duration_ms": 0,
                "status_category": "NETWORK_FAILURE", "parsed_count": 0, "error_detail": ""}
        self._throttle()
        t0 = time.monotonic()
        try:
            r = self.s.get(url, timeout=40)
        except Exception as e:
            info["duration_ms"] = int((time.monotonic() - t0) * 1000)
            info["error_detail"] = f"{type(e).__name__}: {str(e)[:120]}"
            self._last = time.monotonic()
            return [], info
        info["duration_ms"] = int((time.monotonic() - t0) * 1000)
        self._last = time.monotonic()
        info["http_status"] = r.status_code
        info["content_type"] = r.headers.get("Content-Type", "")
        info["response_bytes"] = len(r.content or b"")
        body = (r.text or "")[:200]

        if r.status_code in (429, 503):
            info["status_category"] = "SEC_RATE_LIMITED"; info["error_detail"] = body
            return [], info
        if r.status_code == 404:
            info["status_category"] = "NOT_PUBLISHED"; return [], info
        if r.status_code in (401, 403):
            info["status_category"] = ("NOT_PUBLISHED"
                                       if ("AccessDenied" in body or "NoSuchKey" in body)
                                       else "SEC_FORBIDDEN")
            info["error_detail"] = body
            return [], info
        if r.status_code != 200:
            info["status_category"] = "NETWORK_FAILURE"
            info["error_detail"] = f"HTTP {r.status_code}"
            return [], info

        rows, fmt = _parse_idx(r.text)
        info["parsed_count"] = len(rows)
        if rows:
            info["status_category"] = "SUCCESS"
            info["error_detail"] = f"fmt={fmt}"
        else:
            info["status_category"] = "PARSE_FAILURE"
            info["error_detail"] = "200 OK but 0 parsable rows"
        return rows, info

    def probe_index(self, d: date):
        base, stamp, tried, last = self.index_base(d), f"{d:%Y%m%d}", [], None
        best = None
        for pattern in INDEX_PATTERNS:
            fname = pattern.format(d=stamp)
            rows, info = self._probe_one(base + fname, d)
            tried.append(f"{fname}={info['http_status']}/{info['parsed_count']}")
            if info["status_category"] == "SUCCESS":
                info["error_detail"] = ("tried " + ", ".join(tried) + " | " +
                                        info["error_detail"])[:200]
                return rows, info
            # keep the most informative failure: a 200-but-unparsable file beats a 403
            if best is None or info["status_category"] == "PARSE_FAILURE":
                best = info
            last = info
        out = best or last
        out["error_detail"] = ("tried " + ", ".join(tried) + " | " +
                               (out.get("error_detail") or ""))[:200]
        return [], out

    def daily_index(self, d: date):
        rows, _ = self.probe_index(d)
        return rows


def _dim_key(e):
    d = e.get("dim") or e.get("dimensions")
    if not d:
        return ""
    if isinstance(d, dict):
        return ";".join(f"{k}={d[k]}" for k in sorted(d))
    return str(d)


def raw_fact_rows(cik, cf, source_kind="companyfacts", today=None):
    rows, source_count, skipped = [], 0, 0
    t0 = today or date.today()
    cutoff = date(t0.year - SURVIVAL_RECENT_YEARS, t0.month, min(t0.day, 28)).isoformat()
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json"
    for taxonomy, tags in (cf.get("facts") or {}).items():
        for tag, body in (tags or {}).items():
            if tag not in TAGSET:
                continue
            for unit, entries in ((body or {}).get("units") or {}).items():
                for e in entries:
                    source_count += 1
                    if "end" not in e or "filed" not in e:
                        skipped += 1; continue
                    if tag in RECENT_SCOPED_TAGS and str(e["end"]) < cutoff:
                        skipped += 1; continue          # outside the survival look-back window
                    try:
                        val = float(e["val"])
                    except Exception:
                        skipped += 1; continue
                    rows.append(dict(
                        cik=str(cik), source_kind=source_kind,
                        accession=e.get("accn"), taxonomy=taxonomy, tag=tag, unit=unit,
                        period_start=e.get("start"), period_end=e["end"],
                        fy=e.get("fy"), fp=e.get("fp"), form=e.get("form"),
                        frame=e.get("frame"), dimension_key=_dim_key(e),
                        decimals=(int(e["decimals"]) if str(e.get("decimals", "")).lstrip("-").isdigit()
                                  else None),
                        value=val, filed_at=e["filed"], source_url=url))
    return {"rows": rows, "source_count": source_count, "skipped": skipped}