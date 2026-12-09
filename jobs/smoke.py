import os, sys, requests
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.ingest.sec import SEC, facts_rows
UA = os.environ.get("SEC_UA", "ASYM-X Research you@yourdomain.com")
checks = []
def check(name, fn):
    try: checks.append((name, True, fn()))
    except Exception as e: checks.append((name, False, f"{type(e).__name__}: {e}"))

sec = SEC(UA)
check("SEC master", lambda: f"{len(sec.tickers())} registrants")
check("SEC XBRL VRT", lambda: f"{len(facts_rows('1674101', sec.companyfacts('1674101')))} rows")
check("FRED", lambda: requests.get("https://api.stlouisfed.org/fred/series/observations",
      params={"series_id":"DGS10","api_key":os.environ["FRED_API_KEY"],"file_type":"json"},timeout=30).raise_for_status() or "ok")
check("TwelveData", lambda: requests.get("https://api.twelvedata.com/time_series",
      params={"symbol":"AAPL","interval":"1day","apikey":os.environ["TWELVEDATA_API_KEY"]},timeout=30).json().get("status","ok"))
check("FederalRegister", lambda: requests.get("https://www.federalregister.gov/api/v1/documents.json",
      params={"per_page":1},timeout=30).json().get("count"))
check("ClinicalTrials", lambda: requests.get("https://clinicaltrials.gov/api/v2/studies",
      params={"pageSize":1},timeout=30).json().get("totalCount"))
check("USAspending", lambda: requests.get("https://api.usaspending.gov/api/v2/references/agency/1/",timeout=30).status_code)
check("openFDA", lambda: requests.get("https://api.fda.gov/drug/event.json",params={"limit":1},timeout=30).status_code)

for n, ok, d in checks: print(f"{'PASS' if ok else 'FAIL'}  {n}: {d}")
sys.exit(0 if all(ok for _, ok, _ in checks) else 1)
