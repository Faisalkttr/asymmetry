import os, requests
SERIES = ["DGS10","FEDFUNDS","BAMLH0A0HYM2","DTWEXBGS","INDPRO","UNRATE",
          "CPIAUCSL","DCOILWTICO","NFCI","TOTALSL"]
def observations(series_id, asof):
    """realtime_start=realtime_end=asof -> only what was known on that date (ALFRED)."""
    r = requests.get("https://api.stlouisfed.org/fred/series/observations",
        params={"series_id": series_id, "api_key": os.environ["FRED_API_KEY"], "file_type": "json",
                "realtime_start": asof, "realtime_end": asof}, timeout=30)
    r.raise_for_status()
    return r.json().get("observations", [])