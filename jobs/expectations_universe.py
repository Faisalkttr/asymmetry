"""Universe expectations diagnostic (R8): FY rev/margin/shares from snapshot,
Dec31 prices Twelve Data batched, implied growth distribution. No ranking."""
import os, sys, json, gzip, glob, urllib.request, time, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.expectations import implied_growth

comps = [json.loads(l) for l in gzip.open('snapshot_dl/companies.jsonl.gz', 'rt')]
cik2ticker = {r[0]: r[1] for r in comps}
best = {}
for f in sorted(glob.glob('snapshot_dl/chunks/*.jsonl.gz')):
    for l in gzip.open(f, 'rt'):
        r = json.loads(l)
        if r[1] not in cik2ticker: continue
        t = cik2ticker[r[1]]
        if r[10] == 'FY' and r[3] in ('RevenueFromContractWithCustomerExcludingAssessedTax','RevenueFromContractWithCustomerIncludingAssessedTax','SalesRevenueNet','Revenues','OperatingIncomeLoss'):
            k = (t, r[3])
            if k not in best or r[8] > best[k][8]: best[k] = r
        if r[3] == 'EntityCommonStockSharesOutstanding':
            k = (t, 'shares')
            if k not in best or r[13] > best[k][13]: best[k] = r

key = os.environ['TWELVEDATA_API_KEY']
tickers = [r[1] for r in comps]
prices = json.load(open('prices_cache.json')) if os.path.exists('prices_cache.json') else {}
tickers_all=tickers
tickers=[t for t in tickers if t not in prices]
for i in range(0, len(tickers), 8):
    batch = ','.join(tickers[i:i+8])
    url = f"https://api.twelvedata.com/quote?symbol={batch}&apikey={key}"
    try:
        data = json.load(urllib.request.urlopen(url, timeout=60))
    except Exception as e:
        print('batch error', i, e); continue
    if 'symbol' in data: data = {data['symbol']: data}
    for sym, q in (data or {}).items():
        if isinstance(q, dict) and q.get('close'):
            prices[sym] = float(q['close'])
    time.sleep(61)  # free tier rate limit
missing=[t for t in tickers if t not in prices]
tok=os.environ.get('TIINGO_TOKEN')
if missing and tok:
    for t in missing[:200]:
        try:
            req=urllib.request.Request(f'https://api.tiingo.com/iex/{t}',headers={'Authorization':f'Token {tok}'})
            d=json.load(urllib.request.urlopen(req,timeout=30))
            if d and d[0].get('last'): prices[t]=float(d[0]['last'])
        except Exception: pass
        time.sleep(1)
json.dump(prices, open('prices_cache.json','w'))
print('prices', len(prices), 'of', len(tickers_all))

stats = collections.Counter(); results = []
for t in tickers_all:
    rev = next((best.get((t,tag)) for tag in ('RevenueFromContractWithCustomerExcludingAssessedTax','RevenueFromContractWithCustomerIncludingAssessedTax','SalesRevenueNet','Revenues') if best.get((t,tag))), None)
    op = best.get((t, 'OperatingIncomeLoss')); sh = best.get((t, 'shares'))
    if not (rev and op and sh and t in prices):
        stats['UNKNOWN_INPUT'] += 1; continue
    margin = float(op[5]) / float(rev[5]) if float(rev[5]) else None
    r = implied_growth(prices[t] * float(sh[5]), float(rev[5]), margin, 0.30)
    stats[r['status']] += 1
    if r['status'] == 'OK':
        results.append((t, round(r['implied_growth_5y'] * 100, 1)))
results.sort(key=lambda x: x[1])
print('EXPECTATIONS UNIVERSE REPORT')
print(dict(stats))
if results:
    print('median_implied_pct', results[len(results)//2][1])
    print('lowest10', results[:10])
    print('highest10', results[-10:])
json.dump({'stats': dict(stats), 'results': results}, open('expectations_universe.json', 'w'))
