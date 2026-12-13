"""Step 0 re-ingest into facts_raw only. SEC-only, zero price credits, idempotent.
No reference to the dropped legacy facts table."""
import os, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, facts_store
from asymx.ingest.sec import SEC, raw_fact_rows


def main():
    run_id = uuid.uuid4().hex[:12]
    sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        targets = c.execute("""SELECT DISTINCT c.cik, c.ticker FROM companies c
                               WHERE c.active
                                  OR EXISTS (SELECT 1 FROM facts_raw f WHERE f.cik=c.cik)
                               ORDER BY c.ticker""").fetchall()
    print(f"STEP 0 fact repair · run {run_id} · {len(targets)} companies · SEC only, no price credits")

    tot = dict(source=0, inserted=0, dedup=0, conflicts=0, skipped=0, bad=0, errors=0)
    for r in targets:
        try:
            cf = sec.companyfacts(r["cik"])
            payload = raw_fact_rows(r["cik"], cf)
            rec = facts_store.ingest_company(S.neon_dsn, r["cik"], r["ticker"], payload, run_id)
            tot["source"] += rec["source_count"]; tot["inserted"] += rec["inserted_count"]
            tot["dedup"] += rec["dedup_exact_count"]; tot["conflicts"] += rec["conflict_count"]
            tot["skipped"] += rec["skipped_count"]
            if not rec["reconciled"]:
                tot["bad"] += 1
                print(f"  UNRECONCILED {r['ticker']}: {rec}")
        except Exception as e:
            tot["errors"] += 1
            print(f"  skipped {r['ticker']}: {type(e).__name__} {str(e)[:110]}")
            continue

    print("\n=== SOURCE-TO-STORAGE RECONCILIATION ===")
    print(f"source observations   : {tot['source']:,}")
    print(f"inserted (new)        : {tot['inserted']:,}")
    print(f"deduplicated (exact)  : {tot['dedup']:,}")
    print(f"skipped (no identity) : {tot['skipped']:,}")
    print(f"contradictions logged : {tot['conflicts']:,}")
    print(f"companies unreconciled: {tot['bad']}   errors: {tot['errors']}")
    ok = tot["source"] == tot["inserted"] + tot["dedup"] + tot["skipped"]
    print(f"IDENTITY: source == inserted + dedup + skipped -> {ok}")

    with store.conn(S.neon_dsn) as c:
        n = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        d = c.execute("""SELECT COUNT(*) n FROM (
                           SELECT source_context_hash FROM facts_raw
                           GROUP BY source_context_hash HAVING COUNT(DISTINCT value) > 1) t""").fetchone()["n"]
        dur = c.execute("SELECT COUNT(period_start) n FROM facts_raw").fetchone()["n"]
        sh = c.execute("""SELECT COUNT(*) n FROM facts_raw
                          WHERE tag='EntityCommonStockSharesOutstanding'""").fetchone()["n"]
    print(f"\nfacts_raw rows: {n:,}   with duration recorded: {dur:,}")
    print(f"cover-page share observations now stored: {sh:,}")
    print(f"contexts holding contradictory values: {d}")
    print(f"run_id for audit: {run_id}")
    print("NOTE: inserted>0 on a tag-expansion run is expected; idempotency is judged "
          "only between runs with identical source counts (verify_step0 item 5).")


if __name__ == "__main__":
    main()
