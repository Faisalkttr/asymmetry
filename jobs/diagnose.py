"""Trace stages A/B/C for the first N due candidates. SEC free; spends <=N price credits."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

N = int((os.environ.get("DIAGNOSE_N") or "10").strip() or 10)


def main():
    today = date.today()
    sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        cands = c.execute("""SELECT cik,ticker,name,sic,exchange FROM companies
                             WHERE NOT active
                             ORDER BY (screened_on IS NULL) DESC, ticker
                             LIMIT %s""", (N,)).fetchall()
    for r in cands:
        print(f"=== {r['ticker']} ({r['cik']}) sic={r['sic']} exch={r['exchange']}")
        try:
            sub = sec.submissions(r["cik"])
            sic = sub.get("sic") or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)
            print("  A:", f"FATAL {a[2][1]}" if a[2] else "pass", a[1] or "")
            if a[2]:
                continue
            cf = sec.companyfacts(r["cik"])
            b = universe.stage_b(cf, today)
            print("  B:", f"FATAL {b[2][1]}" if b[2] else "pass",
                  f"quarters={len(b[3]['series'])} continuity={b[3]['status']} "
                  f"shares={b[3]['shares']['value']}")
            if b[2]:
                continue
            rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
            cc = universe.stage_c(rows, b[3]["shares"], False, meta, r["exchange"])
            print("  C:", f"FATAL {cc[2][1]}" if cc[2] else "pass",
                  f"provider={prov} price={cc[3].get('price')} cap={cc[3].get('cap')}")
            res = universe.assemble(r["cik"], today, a, b, cc)
            print("  =>", res.status, res.reason_code or "")
        except Exception as e:
            print("  error:", type(e).__name__, str(e)[:120])


if __name__ == "__main__":
    main()