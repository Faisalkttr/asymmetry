import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

def main():
    sec = SEC(S.sec_ua)
    today = date.today()
    
    with store.conn(S.neon_dsn) as c:
        cands = c.execute("SELECT cik,ticker,name,sic FROM companies WHERE NOT active ORDER BY ticker LIMIT 10").fetchall()
    
    print(f"Diagnosing {len(cands)} inactive companies:\n")
    
    for r in cands:
        print(f"--- {r['ticker']} ({r['cik']}) ---")
        try:
            sub = sec.submissions(r["cik"])
            sic = sub.get("sic") or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)
            
            if a[2]:  # Stage A fatal
                print(f"  REJECTED at Stage A: {a[2][1]}")
                print(f"    Detail: {a[0][:3]}")
                continue
            
            cf = sec.companyfacts(r["cik"])
            b = universe.stage_b(cf, today)
            
            if b[2]:  # Stage B fatal
                print(f"  REJECTED at Stage B: {b[2][1]}")
                qf = [f for f in b[0] if f["name"] == "operating_quarters"][0]
                print(f"    Quarters: reported={qf['value']}, positive={qf.get('positive_revenue_quarters', '?')}")
                sh = b[3]["shares"]
                print(f"    Shares: {sh['value']} (confidence={sh['confidence']}, as_of={sh['as_of']})")
                continue
            
            print(f"  Stage A+B passed, checking Stage C...")
            rows, vend, prov = universe.resolve_prices(r["ticker"])
            cc = universe.stage_c(rows, b[3]["shares"], False)
            
            if cc[2]:  # Stage C fatal
                print(f"  REJECTED at Stage C: {cc[2][1]}")
                if rows:
                    closes = [float(x["close"]) for x in rows[:20] if float(x["close"]) > 0]
                    print(f"    Price: median={closes[len(closes)//2] if closes else '?'}")
                else:
                    print(f"    No price data")
            else:
                print(f"  PASSED all stages (should be promoted)")
        except Exception as e:
            print(f"  ERROR: {type(e).__name__}: {e}")
        print()

if __name__ == "__main__":
    main()
