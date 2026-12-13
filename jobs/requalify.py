import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe, quarterly
from asymx.ingest.sec import SEC

EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})


def _env_int(name, default):
    v = (os.environ.get(name) or "").strip()
    return int(v) if v else default


PRICE_COMPANY_CAP = _env_int("REQUALIFY_PRICE_CAP", 200)


def _screen(dsn, res, today):
    universe.persist(dsn, res)
    store.set_screen(dsn, res.cik, res.status,
                     universe.review_days(res.status, res.reason_code), today)


def main():
    today = date.today()
    sec = SEC(S.sec_ua)

    with store.conn(S.neon_dsn) as c:
        active = c.execute("""SELECT cik,ticker,name,sic,exchange FROM companies
                              WHERE active
                              ORDER BY screened_on ASC NULLS FIRST, ticker""").fetchall()

    print(f"requalify {universe.POLICY}: {len(active)} active companies, "
          f"price cap {PRICE_COMPANY_CAP}")

    kept = demoted = indet = quarantined = not_checked = errors = refreshed = 0
    price_used = 0
    sic_pairs = []
    demote_reasons, quarantined_tickers, indet_reasons = {}, [], {}

    for r in active:
        try:
            sub = sec.submissions(r["cik"])
            raw_sic = sub.get("sic")
            if raw_sic:
                sic_pairs.append((str(raw_sic), r["cik"]))
            sic = raw_sic or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)

            cf = None
            if a[2]:
                res = universe.assemble(r["cik"], today, a, EMPTY_B, EMPTY_C)
            else:
                cf = sec.companyfacts(r["cik"])
                b = universe.stage_b(cf, today)
                if b[2]:
                    res = universe.assemble(r["cik"], today, a, b, EMPTY_C)
                elif price_used >= PRICE_COMPANY_CAP:
                    not_checked += 1
                    continue
                else:
                    price_used += 1
                    rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
                    cc = universe.stage_c(rows, b[3]["shares"], True, meta, r["exchange"])
                    res = universe.assemble(r["cik"], today, a, b, cc)

            _screen(S.neon_dsn, res, today)

            # keep continuity labels and quarterly_revenue current on the new logic
            if cf is not None and not a[2] and not b[2]:
                series = quarterly.quarterly_series(cf)
                store.write_quarterly(S.neon_dsn, r["cik"], series)
                with store.conn(S.neon_dsn) as c:
                    c.execute("""UPDATE companies SET reporting_continuity=%s,
                                 operating_start_q=%s WHERE cik=%s""",
                              (b[3]["status"], str(b[3]["start"]), r["cik"]))
                    c.commit()
                refreshed += 1

            if res.status == "INELIGIBLE":
                store.set_active(S.neon_dsn, r["cik"], False)
                demoted += 1
                demote_reasons[res.reason_code] = demote_reasons.get(res.reason_code, 0) + 1
            elif res.status == "INDETERMINATE":
                indet += 1
                indet_reasons[res.reason_code] = indet_reasons.get(res.reason_code, 0) + 1
            elif res.status == "QUARANTINED":
                quarantined += 1
                quarantined_tickers.append(f"{r['ticker']}:{res.reason_code}")
            else:
                kept += 1

        except Exception as e:
            errors += 1
            print(f"requalify skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue

    if sic_pairs:
        n = store.set_sic_many(S.neon_dsn, sic_pairs)
        print(f"sic refreshed for {n} active companies")

    print(f"requalify result: kept={kept} demoted={demoted} indeterminate={indet} "
          f"quarantined={quarantined} not_price_checked={not_checked} "
          f"continuity+quarterly refreshed={refreshed} errors={errors}")
    print(f"price lookups used: {price_used}")
    if demote_reasons:
        print("demotions by reason: " +
              ", ".join(f"{k}={v}" for k, v in sorted(demote_reasons.items(), key=lambda x: -x[1])))
    if indet_reasons:
        print("indeterminate by reason: " +
              ", ".join(f"{k}={v}" for k, v in sorted(indet_reasons.items(), key=lambda x: -x[1])))
    if quarantined_tickers:
        print("QUARANTINED — investigate manually: " + ", ".join(quarantined_tickers[:20]))

    print(store.counts(S.neon_dsn))
    print(universe.coverage_report(S.neon_dsn, today))

    with store.conn(S.neon_dsn) as c:
        due = c.execute("""SELECT COUNT(*) n FROM companies
                           WHERE NOT active
                             AND (next_review_at IS NULL OR next_review_at <= %s)""",
                        (today,)).fetchone()["n"]
        never = c.execute("SELECT COUNT(*) n FROM companies WHERE screened_on IS NULL").fetchone()["n"]
        nosic = c.execute("SELECT COUNT(*) n FROM companies WHERE active AND sic IS NULL").fetchone()["n"]
    print(f"queue: {due} due now, {never} never screened")
    print(f"active companies still missing SIC: {nosic}")


if __name__ == "__main__":
    main()