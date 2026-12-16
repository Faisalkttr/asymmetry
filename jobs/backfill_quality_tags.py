"""One-time backfill of the 5 quality-engine tags for the ACTIVE universe, last 5 years only.

Runs under the client's one-off storage exception (16 Dec 2026): may exceed the 800 MB backfill
line, hard stop at 850 MB (checked every 10 companies; re-run resumes, idempotent). Only the five
quality tags are written; every other tag must be unchanged (verified at the end).

Safe to cancel and re-run: facts_store.ingest_company is idempotent (existing
source_context_hash rows are skipped, contradictions are recorded, nothing is
overwritten). Writes only to facts_raw / fact_ingest_log / fact_conflicts.
Verifies that the row count of every PRE-EXISTING tag is unchanged.
"""
import os, sys, uuid
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, facts_store
from asymx.ingest.sec import SEC, raw_fact_rows, QUALITY_TAGS
from asymx import storage_guard

NEW = set(QUALITY_TAGS)


def counts(dsn):
    with store.conn(dsn) as c:
        rows = c.execute("SELECT tag, COUNT(*) n FROM facts_raw GROUP BY tag").fetchall()
        size = c.execute("SELECT pg_database_size(current_database()) s").fetchone()["s"]
    return {r["tag"]: r["n"] for r in rows}, size


def main():
    sec = SEC(S.sec_ua)
    run_id = f"quality-backfill-{date.today()}-{uuid.uuid4().hex[:8]}"
    with store.conn(S.neon_dsn) as c:
        active = c.execute("SELECT cik, ticker FROM companies WHERE active ORDER BY ticker").fetchall()
    before, size0 = counts(S.neon_dsn)
    print(f"=== QUALITY TAG BACKFILL · {len(active)} active companies · run {run_id} ===")
    print(f"before: {sum(before.values()):,} rows · db {storage_guard.describe(size0)}")
    inserted = conflicts = errors = 0
    if not storage_guard.check(S.neon_dsn, "exception", "quality backfill (one-off exception, hard stop 850 MB)"):
        sys.exit(2)
    for i, r in enumerate(active, 1):
        if i % 10 == 0 and not storage_guard.check(S.neon_dsn, "exception", "quality backfill (mid-run)"):
            print(f"stopped at {i-1}/{len(active)}; re-run later (idempotent)"); sys.exit(2)
        try:
            payload = raw_fact_rows(r["cik"], sec.companyfacts(r["cik"]))
            payload["rows"] = [x for x in payload["rows"] if x["tag"] in NEW]
            rec = facts_store.ingest_company(S.neon_dsn, r["cik"], r["ticker"], payload, run_id)
            inserted += rec.get("inserted_count", 0) or 0
            conflicts += rec.get("conflict_count", 0) or 0
        except Exception as e:
            errors += 1
            print(f"  skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
        if i % 50 == 0:
            print(f"  {i}/{len(active)} … inserted {inserted:,}")
    after, size1 = counts(S.neon_dsn)
    old_changed = {t: (before.get(t, 0), n) for t, n in after.items()
                   if t not in NEW and before.get(t, 0) != n}
    print("\n=== RESULT ===")
    print(f"rows: {sum(before.values()):,} -> {sum(after.values()):,} "
          f"(+{sum(after.values())-sum(before.values()):,}) · db {storage_guard.describe(size1)} "
          f"({(storage_guard.CAPACITY_BYTES-size1)/1e6:,.0f} MB headroom)")
    print(f"errors: {errors} · conflicts recorded: {conflicts}")
    print("pre-existing tags changed: " + ("NONE" if not old_changed else str(old_changed)))
    for t in sorted(NEW, key=lambda t: -after.get(t, 0)):
        print(f"  {t:<65} {before.get(t,0):>7,} -> {after.get(t,0):>7,}")
    if old_changed or errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
