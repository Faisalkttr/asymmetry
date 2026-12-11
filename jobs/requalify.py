import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})

def main():
    today = date.today(); sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        active = c.execute("""SELECT cik,ticker,name,sic,exchange FROM companies
                              WHERE active ORDER BY ticker""").fetchall()
    demoted = kept = indet = 0
    for r in active:
        try:
            sub = sec.submissions(r["cik"])
            a = universe.stage_a(sub, r["ticker"], sub.get("sic") or r["sic"], r["name"], today)
            if a[2]:
                res = universe.assemble(r["cik"], today, a, EMPTY_B, EMPTY_C)
            else:
                b = universe.stage_b(sec.companyfacts(r["cik"]), today)
                if b[2]:
                    res = universe.assemble(r["cik"], today, a, b, EMPTY_C)
                else:
                    rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
                    cc = universe.stage_c(rows, b[3]["shares"], True, meta, r["exchange"])
                    res = universe.assemble(r["cik"], today, a, b, cc)
            universe.persist(S.neon_dsn, res)
            if res.status == "INELIGIBLE":
                store.set_active(S.neon_dsn, r["cik"], False); demoted += 1
            elif res.status == "INDETERMINATE":
                indet += 1          # never demote on inability to evaluate
            else:
                kept += 1
        except Exception as e:
            print(f"requalify skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
    print(f"requalify {universe.POLICY}: kept={kept} demoted={demoted} indeterminate={indet}")
    print(universe.coverage_report(S.neon_dsn, today))

if __name__ == "__main__":
    main()
