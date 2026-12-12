import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date, timedelta, datetime, timezone
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC, facts_rows
from asymx.ingest.prices import twelvedata_eod
from asymx.ingest.fred import SERIES, fetch_vaccine_placeholder if False else SERIES, fetch_vintage


def _env_int(name, default):
    v = (os.environ.get(name) or "").strip()
    return int(v) if v else default


EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})
SCAN_CAP = _env_int("CANDIDATE_SCAN_CAP", 1000)


def _median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _screen(dsn, res, today):
    universe.persist(dsn, res)
    store.set_screen(dsn, res.cik, res.status,
                     universe.review_days(res.status, res.reason_code), today)


def main():
    today = date.today()
    sec = SEC(S.sec_ua)

    # ---- 1) SEC daily index — instrumented, multi-filename ----
    idx_rows, probes, idx_date, idx_status = [], [], None, "NOT_PUBLISHED"
    for back in range(0, 10):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        rows, info = sec.probe_index(d)
        probes.append(info)
        print(f"index {d} -> {info['status_category']} http={info['http_status']} "
              f"bytes={info['response_bytes']} parsed={info['parsed_count']} "
              f"{info['duration_ms']}ms {info['error_detail'][:90]}")
        if info["status_category"] == "SUCCESS":
            idx_rows, idx_date, idx_status = rows, d, "SUCCESS"
            break
        idx_status = info["status_category"]

    with store.conn(S.neon_dsn) as c:
        known = {r["cik"] for r in c.execute("SELECT cik FROM companies").fetchall()}
        active = c.execute("SELECT cik,ticker,exchange FROM companies WHERE active ORDER BY ticker").fetchall()

    mine = [r for r in idx_rows if r["cik"] in known]
    inserted = 0
    if mine:
        with store.conn(S.neon_dsn) as c:
            with c.cursor() as cur:
                cur.executemany(
                    """INSERT INTO filings(accession,cik,form,filed,url)
                       VALUES(%s,%s,%s,%s,%s) ON CONFLICT(accession) DO NOTHING""",
                    [(r["path"].split("/")[-1].replace(".txt", ""), r["cik"], r["form"],
                      r["filed"], "https://www.sec.gov/Archives/" + r["path"]) for r in mine])
                inserted = len(mine)
            c.commit()
    new_filing_ciks = {r["cik"] for r in mine if r["form"] in ("10-K", "10-Q")}

    with store.conn(S.neon_dsn) as c:
        with c.cursor() as cur:
            cur.executemany(
                """INSERT INTO index_probe_log(run_on,attempted_date,url,http_status,
                     content_type,response_bytes,duration_ms,status_category,parsed_count,
                     inserted_count,error_detail)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                [(today, p["attempted_date"], p["url"], p["http_status"], p["content_type"],
                  p["response_bytes"], p["duration_ms"], p["status_category"],
                  p["parsed_count"], inserted if p["status_category"] == "SUCCESS" else 0,
                  p["error_detail"]) for p in probes])
        c.commit()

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
                res = universe.QualificationResult(
                    cik=r["cik"], as_of=today.isoformat(), status="INELIGIBLE",
                    reason_code="FELL_BELOW_RETENTION_FLOOR", stage="retention")
                _screen(S.neon_dsn, res, today)

    # ---- 3) candidate queue: never-screened first, then due rechecks ----
    n_active = len(active)
    at_target = n_active >= S.universe_size
    if at_target:
        print(f"universe at target ({n_active}/{S.universe_size}) — maintenance only")
        cands = []
    else:
        with store.conn(S.neon_dsn) as c:
            cands = c.execute("""
                SELECT cik,ticker,name,sic,exchange FROM companies
                WHERE NOT active
                  AND (next_review_at IS NULL OR next_review_at <= %s)
                ORDER BY (screened_on IS NULL) DESC, ticker""", (today,)).fetchall()
        print(f"candidate queue: {len(cands)} due (never-screened first)")

    sic_by_cik = {}
    pass1 = []
    for r in cands[:SCAN_CAP]:
        try:
            sub = sec.submissions(r["cik"])
            raw_sic = sub.get("sic")
            if raw_sic:
                sic_by_cik[r["cik"]] = str(raw_sic)
            sic = raw_sic or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)
            if a[2]:
                _screen(S.neon_dsn, universe.assemble(r["cik"], today, a, EMPTY_B, EMPTY_C), today)
                continue
            cf = sec.companyfacts(r["cik"])
            b = universe.stage_b(cf, today)
            if b[2]:
                _screen(S.neon_dsn, universe.assemble(r["cik"], today, a, b, EMPTY_C), today)
                continue
            pass1.append((r, a, b, cf))
        except Exception as e:
            print(f"stage A/B skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue

    if sic_by_cik:
        n = store.set_sic_many(S.neon_dsn, [(v, k) for k, v in sic_by_cik.items()])
        print(f"sic refreshed for {n} scanned companies")

    # ---- 4) Stage C — paced, only A+B-eligible ----
    budget = max(S.price_budget - len(refresh_tickers), 0)
    print(f"stage C: {len(pass1)} eligible, budget {budget}, scan cap {SCAN_CAP}")
    for (r, a, b, cf) in pass1[:budget]:
        try:
            rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
            cc = universe.stage_c(rows, b[3]["shares"], False, meta, r["exchange"])
            res = universe.assemble(r["cik"], today, a, b, cc)
            _screen(S.neon_dsn, res, today)
            if res.qualified:
                store.set_active(S.neon_dsn, r["cik"], True)
                store.insert_facts(S.neon_dsn, facts_rows(r["cik"], cf))
                with store.conn(S.neon_dsn) as c:
                    c.execute("""UPDATE companies SET reporting_continuity=%s,
                                 operating_start_q=%s, security_class=%s, sic=%s
                                 WHERE cik=%s""",
                              (b[3]["status"], str(b[3]["start"]),
                               a[0][1].get("value"),
                               sic_by_cik.get(r["cik"], r["sic"]), r["cik"]))
                    c.commit()
                n_active += 1
        except Exception as e:
            print(f"stage C skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue
        if n_active >= S.universe_size:
            break

    # ---- 5) facts refresh ----
    fact_rows = []
    for r in active:
        if r["cik"] in new_filing_ciks:
            try:
                fact_rows += facts_rows(r["cik"], sec.companyfacts(r["cik"]))
            except Exception as e:
                print(f"facts refresh skipped {r['ticker']}: {type(e).__name__}")
    if fact_rows:
        store.insert_facts(S.neon_dsn, fact_rows)

    # ---- 6) diagnostics ----
    counts = store.counts(S.neon_dsn)
    print(counts)
    print(universe.coverage_report(S.neon_dsn, today))
    with store.conn(S.neon_dsn) as c:
        q = c.execute("""SELECT COUNT(*) n FROM companies
                         WHERE NOT active AND (next_review_at IS NULL OR next_review_at <= %s)""",
                      (today,)).fetchone()["n"]
        nev = c.execute("SELECT COUNT(*) n FROM companies WHERE screened_on IS NULL").fetchone()["n"]
        nosic = c.execute("SELECT COUNT(*) n FROM companies WHERE active AND sic IS NULL").fetchone()["n"]
    print(f"queue: {q} due now, {nev} never screened")
    print(f"active companies still missing SIC: {nosic}")

    # ---- 7) macro — best effort ----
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
    print(f"macro: {len(macro_rows)} rows | " + ("; ".join(notes[:4]) if notes else "clean"))

    with store.conn(S.neon_dsn) as c:
        obs = c.execute("SELECT MAX(filed) d FROM filings").fetchone()["d"]
        c.execute("""INSERT INTO pipeline_status(id,last_success_at,latest_index_date,
                       latest_filing_observed,latest_filing_inserted,index_status,
                       universe,facts,filings,notes)
                     VALUES(1,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (id) DO UPDATE SET
                       last_success_at=EXCLUDED.last_success_at,
                       latest_index_date=COALESCE(EXCLUDED.latest_index_date,
                                                  pipeline_status.latest_index_date),
                       latest_filing_observed=EXCLUDED.latest_filing_observed,
                       latest_filing_inserted=EXCLUDED.latest_filing_inserted,
                       index_status=EXCLUDED.index_status,
                       universe=EXCLUDED.universe, facts=EXCLUDED.facts,
                       filings=EXCLUDED.filings, notes=EXCLUDED.notes""",
                  (datetime.now(timezone.utc), idx_date,
                   max((r["filed"] for r in idx_rows), default=None), obs, idx_status,
                   counts.get("universe"), counts.get("facts"), counts.get("filings"),
                   "; ".join(notes[:4])))
        c.commit()


if __name__ == "__main__":
    main()