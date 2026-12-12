import time, requests, re
from datetime import date

_PLACEHOLDER_LOCAL = {"you", "your", "placeholder", "todo", "fixme", "changeme", "admin"}
_PLACEHOLDER_DOMAIN = {"yourdomain.com", "placeholder.com", "changeme.com", "todo.com"}


class SEC:
    """Fair-access: <=10 req/s aggregate; self-limit 5 req/s.
    UA must CONTAIN a real (non-placeholder) contact email."""
    def __init__(self, user_agent: str):
        m = re.search(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", user_agent)
        if not m:
            raise ValueError(f"SEC UA must contain a contact email. Got: {user_agent!r}")
        local, domain = m.group(1).lower(), m.group(2).lower()
        if local in _PLACEHOLDER_LOCAL or domain in _PLACEHOLDER_DOMAIN:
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
            r = self.s.get(url, timeout=40); self._last = time.monotonic()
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

    def index_url(self, d: date):
        q = (d.month - 1) // 3 + 1
        return (f"https://www.sec.gov/Archives/edgar/daily-index/"
                f"{d.year}/QTR{q}/master.{d:%Y%m%d}.idx")

    def probe_index(self, d: date):
        """Single attempt, fully instrumented, no internal retry.
        Returns (rows, info) so the caller can log the whole chain per date."""
        url = self.index_url(d)
        info = {"attempted_date": d.isoformat(), "url": url, "http_status": None,
                "content_type": None, "response_bytes": 0, "duration_ms": 0,
                "status_category": "NETWORK_FAILURE", "parsed_count": 0, "error_detail": ""}
        self._throttle()
        t0 = time.monotonic()
        try:
            r = self.s.get(url, timeout=40)
        except Exception as e:
            info["duration_ms"] = int((time.monotonic() - t0) * 1000)
            info["error_detail"] = f"{type(e).__name__}: {str(e)[:150]}"
            self._last = time.monotonic()
            return [], info
        info["duration_ms"] = int((time.monotonic() - t0) * 1000)
        self._last = time.monotonic()
        info["http_status"] = r.status_code
        info["content_type"] = r.headers.get("Content-Type", "")
        info["response_bytes"] = len(r.content or b"")
        if r.status_code in (429, 503):
            info["status_category"] = "SEC_RATE_LIMITED"
            info["error_detail"] = (r.text or "")[:150]
            return [], info
        if r.status_code in (401, 403):
            info["status_category"] = "SEC_FORBIDDEN"
            info["error_detail"] = (r.text or "")[:150]
            return [], info
        if r.status_code == 404:
            info["status_category"] = "NOT_PUBLISHED"
            return [], info
        if r.status_code != 200:
            info["status_category"] = "NETWORK_FAILURE"
            info["error_detail"] = f"HTTP {r.status_code}"
            return [], info
        try:
            rows = [dict(zip(("cik", "name", "form", "filed", "path"), p))
                    for l in r.text.splitlines()
                    if len(p := l.split("|")) == 5 and p[0].isdigit()]
        except Exception as e:
            info["status_category"] = "PARSE_FAILURE"
            info["error_detail"] = f"{type(e).__name__}: {str(e)[:150]}"
            return [], info
        info["parsed_count"] = len(rows)
        info["status_category"] = "SUCCESS" if rows else "SUCCESS_NO_RELEVANT_FILINGS"
        return rows, info

    def daily_index(self, d: date):
        rows, _ = self.probe_index(d)
        return rows


TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "GrossProfit",
        "OperatingIncomeLoss", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities",
        "PaymentsToAcquirePropertyPlantAndEquipment", "ShareBasedCompensation",
        "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "InterestExpense",
        "AccountsReceivableNetCurrent", "InventoryNet", "ContractWithCustomerLiabilityCurrent",
        "ResearchAndDevelopmentExpense", "CommonStockSharesOutstanding"]


def facts_rows(cik, cf):
    out = []
    for ns, tags in cf.get("facts", {}).items():
        for tag in TAGS:
            for unit, entries in tags.get(tag, {}).get("units", {}).items():
                for e in entries:
                    if e.get("form") in ("10-Q", "10-K") and "end" in e and "filed" in e:
                        out.append(dict(cik=cik, tag=tag, val=e["val"], unit=unit,
                            period_end=e["end"], fy=e.get("fy"), fp=e.get("fp"), form=e["form"],
                            accession=e.get("accn"), filed=e["filed"],
                            source_url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json",
                            kind="reported", confidence=1.0))
    return out
