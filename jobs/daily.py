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
    refresh = active[date.today().toordinal() % 2::2]
    cand_budget = max(S.price_budget - len(refresh), 0)
    check = cands[:cand_budget]
    px = twelvedata_eod([r["ticker"] for r in refresh] + [r["ticker"] for r in check])

    promoted, fact_rows = [], []
    for r in check:
        rows = px.get(r["ticker"])
        if not rows:
            continue
        sub = sec.submissions(r["cik"])
        if sub.get("entityType") != "operating" or sub.get("sic") in SHELL_SIC:
            continue
        cf = sec.companyfacts(r["cik"])
        last = float(rows[0]["close"]); adv = adv_dollar(rows)
        if qualifies(last, adv, latest_shares(cf), operating_quarters(cf)):
            promoted.append(r["cik"])
            fact_rows += facts_rows(r["cik"], cf)
            n_active += 1
        if n_active >= S.universe_size:
            break

    for r in active:
        if r["cik"] in new_filing_ciks:
            fact_rows += facts_rows(r["cik"], sec.companyfacts(r["cik"]))

    if promoted:
        with store.conn(S.neon_dsn) as c:
            c.execute("UPDATE companies SET active=TRUE WHERE cik = ANY(%s)", (promoted,))
            c.commit()
    store.insert_facts(S.neon_dsn, fact_rows)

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
