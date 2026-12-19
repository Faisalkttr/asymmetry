import os, requests
from datetime import date, timedelta


class MacroIngestDisabled(RuntimeError):
    pass


def _require_enabled():
    """Macro ingestion is frozen unless ALLOW_MACRO_INGEST=true (client freeze, Dec 2026).
    Defence in depth: gating the workflow does not stop another trigger path."""
    if str(os.environ.get("ALLOW_MACRO_INGEST", "")).strip().lower() != "true":
        raise MacroIngestDisabled("FRED/macro ingestion is frozen; set ALLOW_MACRO_INGEST=true "
                                  "only with the client's approval")


SERIES = ["DGS10", "FEDFUNDS", "BAMLH0A0HYM2", "DTWEXBGS", "INDPRO", "UNRATE",
          "CPIAUCSL", "DCOILWTICO", "NFCI", "TOTALSL"]
BASE = "https://api.stlouisfed.org/fred/series/observations"


def observations(series_id, asof):
    """Strict vintage fetch (kept for callers that want an exception on failure)."""
    _require_enabled()
    r = requests.get(BASE, params={
        "series_id": series_id, "api_key": os.environ["FRED_API_KEY"], "file_type": "json",
        "realtime_start": asof, "realtime_end": asof}, timeout=30)
    r.raise_for_status()
    return r.json().get("observations", [])


def fetch_vintage(series_id, asof, max_lookback=10):
    """Vintage-safe, failure-tolerant.

    Tries the requested vintage date; if FRED rejects it (HTTP 400 — future date or
    no vintage yet), walks back day by day until a valid vintage is found.

    Returns (rows, vintage_used, note). The vintage ACTUALLY used is returned so the
    caller stores an honest as-of date — we never silently substitute latest data
    under today's label.
    """
    _require_enabled()
    key = os.environ.get("FRED_API_KEY", "")
    if not key:
        return [], None, "no FRED_API_KEY"
    y, m, d = map(int, str(asof)[:10].split("-"))
    start = date(y, m, d)
    last_err = ""
    for lag in range(max_lookback + 1):
        v = (start - timedelta(days=lag)).isoformat()
        try:
            r = requests.get(BASE, params={
                "series_id": series_id, "api_key": key, "file_type": "json",
                "realtime_start": v, "realtime_end": v}, timeout=30)
        except Exception as e:
            last_err = f"{type(e).__name__}"
            continue
        if r.status_code == 200:
            try:
                rows = r.json().get("observations", [])
            except Exception:
                rows = []
            note = "" if lag == 0 else f"vintage rolled back {lag}d to {v}"
            return rows, v, note
        # 400 = bad parameter/vintage -> try an earlier date. Anything else -> stop.
        try:
            last_err = f"HTTP {r.status_code}: {r.json().get('error_message', r.text[:120])}"
        except Exception:
            last_err = f"HTTP {r.status_code}: {r.text[:120]}"
        if r.status_code != 400:
            return [], None, last_err
    return [], None, last_err or "no valid vintage found"
