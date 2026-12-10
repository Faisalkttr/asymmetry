import os, time, requests

def twelvedata_eod(symbols):
    """Daily workhorse. Free: 8 credits/min, 800/day. One symbol = one credit."""
    key = os.environ["TWELVEDATA_API_KEY"]; out = {}
    for i, sym in enumerate(symbols):
        r = requests.get("https://api.twelvedata.com/time_series",
            params={"symbol": sym, "interval": "1day", "outputsize": 70, "apikey": key}, timeout=30)
        j = r.json()
        if j.get("status") == "error": out[sym] = None
        else: out[sym] = j.get("values", [])
        if (i + 1) % 8 == 0: time.sleep(60)   # respect 8/min
    return out

def tiingo_eod(ticker, start):
    """Cross-check + adjustments. Free: 50/h, 1000/day, 500 unique symbols/month."""
    r = requests.get(f"https://api.tiingo.com/tiingo/daily/{ticker}/prices",
        params={"startDate": start, "token": os.environ["TIINGO_TOKEN"]}, timeout=30)
    r.raise_for_status(); return r.json()

def adv_dollar(rows):
    """30-day avg daily dollar volume from EOD close*volume."""
    vals = [float(x["close"]) * float(x["volume"]) for x in rows if x.get("volume")]
    return sum(vals) / len(vals) if vals else 0.0
