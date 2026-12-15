"""One-time backfill of the 18 survival-risk tags for the ACTIVE universe.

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
from asymx.ingest.sec import SEC, raw_fact_rows

NEW = {
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "ShortTermBorrowings", "LongTermDebt", "ConvertibleDebt", "ConvertibleNotesPayable",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive",
    "LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent", "InterestExpenseDebt",
    "WeightedAverageNumberOfSharesOutstandingBasic",
}


def counts(dsn):
    with store.conn(dsn) as c:
        rows = c.execute("SELECT tag, COUNT(*) n FROM facts_raw GROUP BY tag").fetchall()
        size = c.execute("SELECT pg_database_size(current_database()) s").fetchone()["s"]
    return {r["tag"]: r["n"] for r in rows}, size


def main():
    sec = SEC(S.sec_ua)
    run_id = f"survival-backfill-{date.today()}-{uuid.uuid4().hex[:8]}"
    with store.conn(S.neon_dsn) as c:
        active = c.execute("SELECT cik, ticker FROM companies WHERE active ORDER BY ticker").fetchall()
    before, size0 = counts(S.neon_dsn)
    print(f"=== SURVIVAL TAG BACKFILL · {len(active)} active companies · run {run_id} ===")
    print(f"before: {sum(before.values()):,} rows · db {size0/1e6:,.0f} MB")
    inserted = conflicts = errors = 0
    for i, r in enumerate(active, 1):
        try:
            payload = raw_fact_rows(r["cik"], sec.companyfacts(r["cik"]))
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
          f"(+{sum(after.values())-sum(before.values()):,}) · db {size1/1e6:,.0f} MB "
          f"({1000-size1/1e6:,.0f} MB headroom)")
    print(f"errors: {errors} · conflicts recorded: {conflicts}")
    print("pre-existing tags changed: " + ("NONE" if not old_changed else str(old_changed)))
    for t in sorted(NEW, key=lambda t: -after.get(t, 0)):
        print(f"  {t:<65} {before.get(t,0):>7,} -> {after.get(t,0):>7,}")
    if old_changed or errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
