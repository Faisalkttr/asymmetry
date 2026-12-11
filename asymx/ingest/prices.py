import os, time, requests

def twelvedata_call(symbol, outputsize=70):
    """Returns (rows, message, meta). meta carries currency/exchange/type — the fields
    needed for instrument validation. Previously discarded."""
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        return None, "no api key", {}
    try:
        r = requests.get("https://api.twelvedata.com/time_series",
            params={"symbol": symbol, "interval": "1day",
                    "outputsize": outputsize, "apikey": key}, timeout=30)
        j = r.json()
    except Exception as e:
        return None, f"{type(e).__name__}", {}
    if j.get("status") == "error":
        return None, str(j.get("message", "error")), {}
    return j.get("values", []), "", (j.get("meta") or {})

def twelvedata_eod(symbols, outputsize=70):
    """Batch fetch. Free: 8 credits/min, 800/day. One symbol = one request."""
    out = {}
    for i, sym in enumerate(symbols):
        rows, _, _ = twelvedata_call(sym, outputsize)
        out[sym] = rows
        if (i + 1) % 8 == 0:
            time.sleep(60)
    return out

def tiingo_eod(ticker, start):
    """Cross-check provider. Free: 50/h, 1000/day, 500 unique symbols/month."""
    token = os.environ.get("TIINGO_TOKEN", "")
    if not token:
        raise RuntimeError("TIINGO_TOKEN not set")
    r = requests.get(f"https://api.tiingo.com/tiingo/daily/{ticker}/prices",
        params={"startDate": start, "token": token}, timeout=30)
    r.raise_for_status()
    return r.json()

def adv_dollar(rows):
    vals = [float(x["close"]) * float(x["volume"]) for x in rows if x.get("volume")]
    return sum(vals) / len(vals) if vals else 0.0
