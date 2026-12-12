import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

INSTANT_TAGS = [
    "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "LongTermDebtCurrent",
    "DebtCurrent", "OperatingLeaseLiability", "AccountsReceivableNetCurrent", "InventoryNet",
    "AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquity",
    "CommonStockSharesOutstanding", "ContractWithCustomerLiabilityCurrent",
    "ContractWithCustomerLiabilityNoncurrent", "RevenueRemainingPerformanceObligation",
]

# The 16 tags the legacy lossy pipeline used — for like-for-like defect quantification.
LEGACY_TAGS = [
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "GrossProfit",
    "OperatingIncomeLoss", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities",
    "PaymentsToAcquirePropertyPlantAndEquipment", "ShareBasedCompensation",
    "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "InterestExpense",
    "AccountsReceivableNetCurrent", "InventoryNet", "ContractWithCustomerLiabilityCurrent",
    "ResearchAndDevelopmentExpense", "CommonStockSharesOutstanding",
]


def one(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchone()


def rows(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def main():
    print("=== STEP 0 EVIDENCE ===\n")
    results = []

    # 1 — quarterly and YTD observations coexist under one accession
    multi = one("""SELECT COUNT(*) n FROM (
                     SELECT cik,tag,unit,period_end,accession FROM facts_raw
                     WHERE period_start IS NOT NULL
                     GROUP BY 1,2,3,4,5 HAVING COUNT(DISTINCT period_start) > 1) t""")["n"]
    coll = one("""
        WITH restricted AS (
          SELECT cik, tag, period_end, fp, accession FROM facts_raw
          WHERE form IN ('10-Q','10-K') AND tag = ANY(%s))
        SELECT COUNT(*) obs,
               COUNT(DISTINCT (cik, tag, COALESCE(period_end::text,''),
                               COALESCE(fp,''), COALESCE(accession,''))) slots
        FROM restricted""", (LEGACY_TAGS,))
    lost = coll["obs"] - coll["slots"]
    results.append(("1. Quarter/YTD coexist under one accession", multi > 0,
                    f"{multi:,} keys hold >1 duration; like-for-like legacy-tag/form "
                    f"observations={coll['obs']:,}, legacy key slots={coll['slots']:,}, "
                    f"observations the old key could not hold={lost:,}"))

    # 2 — period_start populated among DURATION tags (instant facts legitimately NULL)
    r = one("""SELECT COUNT(*) n, COUNT(period_start) s FROM facts_raw
               WHERE tag <> ALL(%s)""", (INSTANT_TAGS,))
    n, s = r["n"], r["s"]
    pct = (s / n) if n else 0
    results.append(("2. period_start populated (duration tags only)",
                    n > 0 and pct >= 0.999, f"{s:,}/{n:,} = {pct:.4%}"))

    # 3 — original AND amended observations preserved
    am = rows("""SELECT form, COUNT(DISTINCT accession) n FROM facts_raw
                 WHERE form IN ('10-Q/A','10-K/A','10-KT/A') GROUP BY form ORDER BY form""")
    ver = one("""SELECT COUNT(*) n FROM (
                   SELECT cik,tag,unit,period_start,period_end FROM facts_raw
                   GROUP BY 1,2,3,4,5 HAVING COUNT(DISTINCT accession) > 1) t""")["n"]
    am_txt = ", ".join(f"{x['form']}={x['n']}" for x in am) or "none found"
    results.append(("3. Amended + original observations preserved", ver > 0,
                    f"{ver:,} economic keys with version history; amendments: {am_txt}"))

    # 4 — source-to-storage reconciliation, latest run
    runs = rows("""SELECT run_id, SUM(source_count) src, SUM(inserted_count) ins,
                          SUM(dedup_exact_count) dd, SUM(skipped_count) sk,
                          SUM(conflict_count) cf, BOOL_AND(reconciled) ok, MIN(created_at) t0
                   FROM fact_ingest_log GROUP BY run_id ORDER BY MIN(created_at)""")
    if not runs:
        results.append(("4. Source-to-storage reconciliation", False, "no ingest log rows"))
    else:
        L = runs[-1]
        ident = L["src"] == L["ins"] + L["dd"] + L["sk"]
        results.append(("4. Source-to-storage reconciliation", bool(L["ok"]) and ident,
                        f"run {L['run_id']}: source={L['src']:,} inserted={L['ins']:,} "
                        f"dedup={L['dd']:,} skipped={L['sk']:,} conflicts={L['cf']:,} "
                        f"identity={ident}"))
        for x in runs:
            print(f"   run {x['run_id']} @ {str(x['t0'])[:19]} "
                  f"src={x['src']:,} ins={x['ins']:,} dd={x['dd']:,} sk={x['sk']:,} cf={x['cf']:,}")

    # 5 — idempotency across EVERY run after the first
    if len(runs) < 2:
        results.append(("5. Re-ingestion idempotent", False,
                        "PENDING — run repair_facts a second time, then re-verify"))
    else:
        later = runs[1:]
        bad = [x["run_id"] for x in later if x["ins"] != 0 or x["cf"] != 0]
        results.append(("5. Re-ingestion idempotent", not bad,
                        f"{len(later)} repeat run(s); "
                        + ("all inserted=0 and no new contradictions" if not bad
                           else f"NON-IDEMPOTENT runs: {bad}")))

    # 6 — REAL invariant, not a hardcoded pass
    tot = one("SELECT COUNT(*) n FROM facts_raw")["n"]
    leg = one("SELECT COUNT(*) n FROM facts")["n"]
    ins_total = one("SELECT COALESCE(SUM(inserted_count),0) n FROM fact_ingest_log")["n"]
    unresolved = one("SELECT COUNT(*) n FROM fact_conflicts WHERE resolution='UNRESOLVED'")["n"]
    ok6 = (tot == ins_total) and (unresolved == 0)
    results.append(("6. No out-of-band writes / no unresolved contradictions", ok6,
                    f"facts_raw={tot:,} == SUM(inserted)={ins_total:,} -> {tot == ins_total}; "
                    f"unresolved contradictions={unresolved}; legacy facts={leg:,} untouched"))

    print()
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} evidence items satisfied.")
    print("Step 1 (PIT read layer) is authorized only when all six pass.")
    if unresolved:
        print("\nUnresolved contradictions require adjudication:")
        for x in rows("""SELECT cik, tag, accession, existing_value, incoming_value
                         FROM fact_conflicts WHERE resolution='UNRESOLVED'
                         ORDER BY created_at DESC LIMIT 15"""):
            print(f"   {x['cik']} {x['tag']} {x['accession']}: "
                  f"{x['existing_value']} vs {x['incoming_value']}")


if __name__ == "__main__":
    main()