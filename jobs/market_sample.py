"""Twelve Data sample (R9): prices for sample tickers, PIT-labelled observed."""
import os, sys, json, urllib.request, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.market_pit import MarketObservation

key = os.environ["TWELVEDATA_API_KEY"]
print("MARKET SAMPLE REPORT")
for sym in ["AAL", "JAKK", "KOPN", "GYRE"]:
    url = f"https://api.twelvedata.com/time_series?symbol={sym}&interval=1day&outputsize=5&apikey={key}"
    data = json.load(urllib.request.urlopen(url, timeout=30))
    vals = data.get("values") or []
    if not vals:
        print(sym, "NO DATA", data.get("message", "")); continue
    v = vals[0]
    obs = MarketObservation(sym, dt.date.fromisoformat(v["datetime"]),
        dt.datetime.now(dt.timezone.utc), dt.datetime.now(dt.timezone.utc),
        "twelvedata", float(v["close"]), None, int(float(v.get("volume") or 0)),
        None, "observed", "snap-2026-12-31")
    obs.validate()
    print(sym, obs.observation_date, obs.close, obs.quality_status)
