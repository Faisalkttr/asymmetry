import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date, timedelta
from asymx.config import S
from asymx import store
from asymx.ingest.sec import SEC, facts_rows
from asymx.ingest.prices import twelvedata_eod, adv_dollar
from asymx.ingest.fred import SERIES, observations
from asymx.universe import latest_shares, operating_quarters, qualifies, SHELL_SIC

def main():
    sec = SEC(S.sec_ua)
    idx_rows = []
    for back in range(0, 6):
        d = date.today() - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            idx_rows = sec.daily_index(d)
            break
        except Exception:
            continue

    with store.conn(S.neon_dsn) as c:
        known = {r["cik"] for r in c.execute("SELECT cik FROM companies").fetchall()}
        active = c.execute("SELECT cik,ticker FROM companies WHERE active ORDER BY ticker").fetchall()
        cands = c.execute("SELECT cik,ticker FROM companies WHERE NOT active ORDER BY ticker").fetchall()

    mine = [r for r in idx_rows if r["cik"] in known]
    if mine:
        with store.conn(S.neon_dsn) as c:
            with c.cursor() as cur:
                cur.executemany(
                    """INSERT INTO filings(accession,cik,form,filed,url)
                       VALUES(%s,%s,%s,%s,%s) ON CONFLICT(accession) DO NOTHING""",
                    [(r["path"].split("/")[-1].replace(".txt", ""), r["cik"], r["form"],
                      r["filed"], "https://www.sec.gov/Archives/" + r["path"]) for r in mine])
            c.commit()
    new_filing_ciks = {r["cik"] for r in mine if r["form"] in ("10-K", "10-Q")}
    if not idx_rows:
        print("no recent SEC index found (will retry next run)")

    n_active = len(active)
    pass1 = []
    for r in cands[:600]:
        sub = sec.submissions(r["cik"])
        a = universe.stage_a(sub, r["ticker"],
                             sub.get("sic"), r["ticker"], date.today())
        if a[2]:
            universe.persist(S.neon_dsn, universe.assemble(
                r["cik"], date.today(), a, ([], [], None, {}), ([], [], None, {})))
            continue
        cf = sec.companyfacts(r["cik"])
        b = universe.stage_b(cf, date.today())
        pass1.append((r, a, b, cf))

    budget = max(S.price_budget - len(refresh_tickers), 0)
    for (r, a, b, cf) in pass1[:budget]:
        rows, vend, prov = universe.resolve_prices(r["ticker"])
        cc = universe.stage_c(rows, b[3]["shares"], False)
        res = universe.assemble(r["cik"], date.today(), a, b, cc)
        universe.persist(S.neon_dsn, res)
        if res.qualified:
            store.set_active(S.neon_dsn, r["cik"], True)
            store.insert_facts(S.neon_dsn, facts_rows(r["cik"], cf))
            with store.conn(S.neon_dsn) as c:
                c.execute("""UPDATE companies SET reporting_continuity=%s,
                             operating_start_q=%s, security_class=%s WHERE cik=%s""",
                          (b[3]["status"], str(b[3]["start"]), a[0][1].get("value"), r["cik"]))
                c.commit()
            n_active += 1
        if n_active >= S.universe_size:
            break

    asof = str(date.today())
    macro_rows = []
    for sid in SERIES:
        for o in observations(sid, asof):
            v = o.get("value")
            if v in (None, "", "."):
                continue
            try:
                macro_rows.append((sid, asof, o["date"], float(v)))
            except Exception:
                continue
    if macro_rows:
        with store.conn(S.neon_dsn) as c:
            with c.cursor() as cur:
                cur.executemany(
                    """INSERT INTO macro(series,asof,obs_date,val)
                       VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""", macro_rows)
            c.commit()
    print(store.counts(S.neon_dsn))

if __name__ == "__main__":
    main()
