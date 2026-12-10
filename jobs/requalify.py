import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

def main():
    today = date.today(); sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        active = c.execute("SELECT cik,ticker,name,sic FROM companies WHERE active").fetchall()
    demoted = kept = 0
    for r in active:
        sub = sec.submissions(r["cik"])
        a = universe.stage_a(sub, r["ticker"], r["sic"], r["name"], today)
        if a[2]:
            res = universe.assemble(r["cik"], today, a, ([], [], None, {}), ([], [], None, {}))
        else:
            cf = sec.companyfacts(r["cik"])
            b = universe.stage_b(cf, today)
            rows, vend, prov = universe.resolve_prices(r["ticker"])
            cc = universe.stage_c(rows, b[3]["shares"], True)
            res = universe.assemble(r["cik"], today, a, b, cc)
        universe.persist(S.neon_dsn, res)
        if res.status == "INELIGIBLE":
            store.set_active(S.neon_dsn, r["cik"], False); demoted += 1
        else:
            kept += 1
    print(f"requalify v1.1: kept={kept} demoted={demoted}")
    print(universe.coverage_report(S.neon_dsn, today))

if __name__ == "__main__":
    main()
