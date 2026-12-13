import time, requests, re
from datetime import date

_PLACEHOLDER_LOCAL = {"you", "your", "placeholder", "todo", "fixme", "changeme", "admin"}
_PLACEHOLDER_DOMAIN = {"yourdomain.com", "placeholder.com", "changeme.com", "todo.com"}

# Tried in order per date. company.idx exists for recent dates where master.idx is absent.
INDEX_PATTERNS = ("company.{d}.idx", "master.{d}.idx", "form.{d}.idx")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# The three daily-index variants share five fields but in different orders.
_COLUMN_ORDERS = (
    ("cik", "name", "form", "filed", "path"),    # master.idx
    ("name", "cik", "form", "filed", "path"),    # company.idx
    ("form", "name", "cik", "filed", "path"),    # form.idx
)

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
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "IncomeTaxExpenseBenefit",
]
TAGSET = set(TAGS)


def _parse_idx(text):
    """Order-agnostic daily-index parser.

    Tries each known column order and keeps the one that validates the most lines
    (CIK all digits, filed an ISO date, path containing '/'). This makes the parser
    self-correcting across master/company/form variants instead of assuming one.
    Returns (rows, order_used).
    """
    lines = [l for l in text.splitlines() if l.count("|") == 4]
    best_rows, best_order = [], None
    for order in _COLUMN_ORDERS:
        rows, ok = [], 0
        for l in lines:
            d = dict(zip(order, (p.strip() for p in l.split("|"))))
            if d["cik"].isdigit() and _DATE_RE.match(d["filed"]) and "/" in d["path"]:
                rows.append(d); ok += 1
        if ok > len(best_rows):
            best_rows, best_order = rows, order
    return best_rows, best_order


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

        rows, order = _parse_idx(r.text)
        info["parsed_count"] = len(rows)
        if rows:
            info["status_category"] = "SUCCESS"
            info["error_detail"] = f"order={order[0]}-first"
        else:
            # 200 but nothing parsed = wrong/unknown format, NOT a success.
            info["status_category"] = "PARSE_FAILURE"
            info["error_detail"] = "200 OK but 0 parsable rows"
        return rows, info

    def probe_index(self, d: date):
        """Try each index filename; first one that actually parses wins."""
        base, stamp, tried, last = self.index_base(d), f"{d:%Y%m%d}", [], None
        for pattern in INDEX_PATTERNS:
            fname = pattern.format(d=stamp)
            rows, info = self._probe_one(base + fname, d)
            tried.append(f"{fname}={info['http_status']}/{info['parsed_count']}")
            last = info
            if info["status_category"] == "SUCCESS":
                info["error_detail"] = "tried " + ", ".join(tried)
                return rows, info
        last["error_detail"] = ("tried " + ", ".join(tried) + " | " +
                                (last.get("error_detail") or ""))[:200]
        return [], last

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


def raw_fact_rows(cik, cf, source_kind="companyfacts"):
    """Preserve EVERY distinguishable source observation for our tag set."""
    rows, source_count, skipped = [], 0, 0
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
