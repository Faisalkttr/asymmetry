import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})

# Cap on COMPANIES price-checked per run, not credits. Worst case a company costs
# up to 3 symbol attempts, so 200 companies ~= 200-600 credits. Keep well under
# the 800/day allowance, especially if daily also runs today.
PRICE_COMPANY_CAP = int(os.environ.get("REQUALIFY_PRICE_CAP", "200"))


def _screen(dsn, res, today):
    """Persist the verdict AND set the next review date, exactly as daily does.
    Without this, requalify leaves stale review dates and the candidate queue
    keeps re-reading companies it already knows about."""
    universe.persist(dsn, res)
    store.set_screen(dsn, res.cik, res.status,
                     universe.review_days(res.status, res.reason_code), today)


def main():
    today = date.today()
    sec = SEC(S.sec_ua)

    # Least-recently-screened first -> natural rotation across runs when the
    # universe is larger than the per-run price cap.
    with store.conn(S.neon_dsn) as c:
        active = c.execute("""SELECT cik,ticker,name,sic,exchange FROM companies
                              WHERE active
                              ORDER BY screened_on ASC NULLS FIRST, ticker""").fetchall()

    print(f"requalify {universe.POLICY}: {len(active)} active companies, "
          f"price cap {PRICE_COMPANY_CAP}")
    print("reminder: this spends Twelve Data credits — do not run on a day "
          "where daily has already used the allowance")

    kept = demoted = indet = quarantined = not_checked = errors = 0
    price_used = 0
    demote_reasons, quarantined_tickers, indet_reasons = {}, [], {}

    for r in active:
        try:
            sub = sec.submissions(r["cik"])
            sic = sub.get("sic") or r["sic"]
            a = universe.stage_a(sub, r["ticker"], sic, r["name"], today)

            if a[2]:
                res = universe.assemble(r["cik"], today, a, EMPTY_B, EMPTY_C)
            else:
                b = universe.stage_b(sec.companyfacts(r["cik"]), today)
                if b[2]:
                    res = universe.assemble(r["cik"], today, a, b, EMPTY_C)
                elif price_used >= PRICE_COMPANY_CAP:
                    # Do not assert anything about a company we did not price.
                    # No log entry, no status change, no review-date change.
                    not_checked += 1
                    continue
                else:
                    price_used += 1
                    rows, vend, prov, meta = universe.resolve_prices(r["ticker"])
                    cc = universe.stage_c(rows, b[3]["shares"], True, meta, r["exchange"])
                    res = universe.assemble(r["cik"], today, a, b, cc)

            _screen(S.neon_dsn, res, today)

            if res.status == "INELIGIBLE":
                store.set_active(S.neon_dsn, r["cik"], False)
                demoted += 1
                demote_reasons[res.reason_code] = demote_reasons.get(res.reason_code, 0) + 1
            elif res.status == "INDETERMINATE":
                # Never demote on inability to evaluate.
                indet += 1
                indet_reasons[res.reason_code] = indet_reasons.get(res.reason_code, 0) + 1
            elif res.status == "QUARANTINED":
                # Data mismatch needs human investigation, not silent removal.
                quarantined += 1
                quarantined_tickers.append(f"{r['ticker']}:{res.reason_code}")
            else:
                kept += 1

        except Exception as e:
            errors += 1
            print(f"requalify skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue

    print(f"requalify result: kept={kept} demoted={demoted} indeterminate={indet} "
          f"quarantined={quarantined} not_price_checked={not_checked} errors={errors}")
    print(f"price lookups used: {price_used}")
    if demote_reasons:
        print("demotions by reason: " +
              ", ".join(f"{k}={v}" for k, v in sorted(demote_reasons.items(), key=lambda x: -x[1])))
    if indet_reasons:
        print("indeterminate by reason: " +
              ", ".join(f"{k}={v}" for k, v in sorted(indet_reasons.items(), key=lambda x: -x[1])))
    if quarantined_tickers:
        print("QUARANTINED — investigate manually: " + ", ".join(quarantined_tickers[:20]))
    if not_checked:
        print(f"{not_checked} companies passed SEC stages but were not price-checked "
              f"(cap reached); they stay active and rotate to the front next run")

    print(store.counts(S.neon_dsn))
    print(universe.coverage_report(S.neon_dsn, today))

    with store.conn(S.neon_dsn) as c:
        due = c.execute("""SELECT COUNT(*) n FROM companies
                           WHERE NOT active
                             AND (next_review_at IS NULL OR next_review_at <= %s)""",
                        (today,)).fetchone()["n"]
        never = c.execute("SELECT COUNT(*) n FROM companies WHERE screened_on IS NULL").fetchone()["n"]
    print(f"queue: {due} due now, {never} never screened")


if __name__ == "__main__":
    main()
