import os, time, threading, collections, requests

# ONE pacer shared by every Twelve Data call in the process — including resolve_prices,
# which previously bypassed pacing entirely and ran at 15-25/min against an 8/min limit.
_TD_LOCK = threading.Lock()
_TD_CALLS = collections.deque()
_TD_PER_MIN = int(os.environ.get("TWELVEDATA_PER_MIN", "8"))
_TD_WINDOW = 61.0


def _pace():
    while True:
        with _TD_LOCK:
            now = time.monotonic()
            while _TD_CALLS and now - _TD_CALLS[0] > _TD_WINDOW:
                _TD_CALLS.popleft()
            if len(_TD_CALLS) < _TD_PER_MIN:
                _TD_CALLS.append(now)
                return
            wait = _TD_WINDOW - (now - _TD_CALLS[0]) + 0.05
        time.sleep(max(wait, 0.05))


def twelvedata_call(symbol, outputsize=70):
    """Returns (rows, message, meta). Paced globally."""
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        return None, "no api key", {}
    _pace()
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
    """Batch fetch. Pacing handled per call — no separate sleep here."""
    out = {}
    for sym in symbols:
        rows, _, _ = twelvedata_call(sym, outputsize)
        out[sym] = rows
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
