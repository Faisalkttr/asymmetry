import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date, timedelta
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC, facts_rows
from asymx.ingest.prices import twelvedata_eod
from asymx.ingest.fred import SERIES, fetch_vintage

EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})

def _median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2

def main():
    today = date.today()
    sec = SEC(S.sec_ua)

    # ---- 1) SEC daily index ----
    idx_rows = []
    for back in range(0, 6):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            idx_rows = sec.daily_index(d)
            break
        except Exception:
            continue

    with store.conn(S.neon_dsn) as c:
        known = {r["cik"] for r in c.execute("SELECT cik FROM companies").fetchall()}
        active = c.execute("SELECT cik,ticker,exchange FROM companies WHERE active ORDER BY ticker").fetchall()
        cands = c.execute("""SELECT cik,ticker,name,sic,exchange FROM companies
                             WHERE NOT active ORDER BY ticker""").fetchall()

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

    # ---- 2) active-universe maintenance ----
    refresh = active[today.toordinal() % 2::2]
    refresh_tickers = [r["ticker"] for r in refresh]
    if refresh_tickers:
        try:
            px = twelvedata_eod(refresh_tickers)
        except Exception as e:
            print("price refresh skipped:", type(e).__name__, str(e)[:120]); px = {}
        prow = []
        for r in refresh:
            for row in (px.get(r["ticker"]) or [])[:60]:
                try:
                    prow.append((r["cik"], row["datetime"][:10],
                                 float(row["close"]), float(row.get("volume", 0) or 0)))
                except Exception:
                    continue
        if prow:
            with store.conn(S.neon_dsn) as c:
                with c.cursor() as cur:
                    cur.executemany(
                        """INSERT INTO prices(cik,trade_date,close,volume)
                           VALUES(%s,%s,%s,%s)
                           ON CONFLICT (cik,trade_date) DO UPDATE
                           SET close=EXCLUDED.close, volume=EXCLUDED.volume""", prow)
                c.commit()
        for r in refresh:
            rows = px.get(r["ticker"]) or []
            closes = [float(x["close"]) for x in rows[:20] if float(x["close"]) > 0]
            if len(closes) < 20:
                continue
            if _median(closes) <= universe.RETAIN["price"]:
                store.set_active(S.neon_dsn, r["cik"], False)
                universe.persist(S.neon_dsn, universe.QualificationResult(
                    cik=r["cik"], as_of=today.isoformat(), status="INELIGIBLE",
                    reason_code="FELL_BELOW_RETENTION_FLOOR", stage="retention"))

    # ---- 3) Stages A and B — SEC only. BOTH short-circuit before any price credit. ----
    pass1 = []
    for r in cands[:600]:
        try:
            sub = sec.submissions(r["cik"])
            sic = sub.get("sic") or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)
            if a[2]:
                universe.persist(S.neon_dsn, universe.assemble(
                    r["cik"], today, a, EMPTY_B, EMPTY_C))
                continue
            cf = sec.companyfacts(r["cik"])
            b = universe.stage_b(cf, today)
            if b[2]:
                universe.persist(S.neon_dsn, universe.assemble(
                    r["cik"], today, a, b, EMPTY_C))
                continue
            pass1.append((r, a, b, cf))
        except Exception as e:
            print(f"stage A/B skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue

    # ---- 4) Stage C — only A+B-eligible candidates reach the price feed ----
    n_active = len(active)
    budget = max(S.price_budget - len(refresh_tickers), 0)
    for (r, a, b, cf) in pass1[:budget]:
        try:
            rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
            cc = universe.stage_c(rows, b[3]["shares"], False, meta, r["exchange"])
            res = universe.assemble(r["cik"], today, a, b, cc)
            universe.persist(S.neon_dsn, res)
            if res.qualified:
                store.set_active(S.neon_dsn, r["cik"], True)
                store.insert_facts(S.neon_dsn, facts_rows(r["cik"], cf))
                with store.conn(S.neon_dsn) as c:
                    c.execute("""UPDATE companies SET reporting_continuity=%s,
                                 operating_start_q=%s, security_class=%s WHERE cik=%s""",
                              (b[3]["status"], str(b[3]["start"]),
                               a[0][1].get("value"), r["cik"]))
                    c.commit()
                n_active += 1
        except Exception as e:
            print(f"stage C skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue
        if n_active >= S.universe_size:
            break

    # ---- 5) facts refresh for active companies with new periodic filings ----
    fact_rows = []
    for r in active:
        if r["cik"] in new_filing_ciks:
            try:
                fact_rows += facts_rows(r["cik"], sec.companyfacts(r["cik"]))
            except Exception as e:
                print(f"facts refresh skipped {r['ticker']}: {type(e).__name__}")
    if fact_rows:
        store.insert_facts(S.neon_dsn, fact_rows)

    # ---- 6) diagnostics first — always printed ----
    print(store.counts(S.neon_dsn))
    print(universe.coverage_report(S.neon_dsn, today))

    # ---- 7) macro — best effort, can never fail the run ----
    macro_rows, notes = [], []
    for sid in SERIES:
        try:
            rows, vintage, note = fetch_vintage(sid, today.isoformat())
        except Exception as e:
            notes.append(f"{sid}: {type(e).__name__}"); continue
        if note:
            notes.append(f"{sid}: {note}")
        if not rows or not vintage:
            continue
        for o in rows:
            v = o.get("value")
            if v in (None, "", "."):
                continue
            try:
                macro_rows.append((sid, vintage, o["date"], float(v)))
            except Exception:
                continue
    if macro_rows:
        try:
            with store.conn(S.neon_dsn) as c:
                with c.cursor() as cur:
                    cur.executemany(
                        """INSERT INTO macro(series,asof,obs_date,val)
                           VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""", macro_rows)
                c.commit()
        except Exception as e:
            print("macro store skipped:", type(e).__name__, str(e)[:120])
    print(f"macro: {len(macro_rows)} rows | " + ("; ".join(notes[:6]) if notes else "clean"))

if __name__ == "__main__":
    main()
