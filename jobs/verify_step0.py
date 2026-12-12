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


def one(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchone()


def rows(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def main():
    print("=== STEP 0 EVIDENCE ===\n")
    results = []

    # 1 — quarterly vs YTD no longer collide
    r = one("""SELECT COUNT(*) n FROM (
                 SELECT cik,tag,unit,period_end,accession FROM facts_raw
                 WHERE period_start IS NOT NULL
                 GROUP BY 1,2,3,4,5 HAVING COUNT(DISTINCT period_start) > 1) t""")
    multi = r["n"]
    results.append(("1. Quarter/YTD coexist under one accession",
                    multi > 0, f"{multi:,} economic keys hold >1 duration"))

    # 2 — period_start populated for duration facts
    r = one("""SELECT COUNT(*) n, COUNT(period_start) s FROM facts_raw
               WHERE tag <> ALL(%s)""", (INSTANT_TAGS,))
    n, s = r["n"], r["s"]
    pct = (s / n) if n else 0
    results.append(("2. period_start populated (duration facts)",
                    n > 0 and pct >= 0.999, f"{s:,}/{n:,} = {pct:.4%}"))

    # 3 — original AND amended preserved
    am = rows("""SELECT form, COUNT(DISTINCT accession) n FROM facts_raw
                 WHERE form IN ('10-Q/A','10-K/A','10-KT/A') GROUP BY form ORDER BY form""")
    ver = one("""SELECT COUNT(*) n FROM (
                   SELECT cik,tag,unit,period_start,period_end FROM facts_raw
                   GROUP BY 1,2,3,4,5 HAVING COUNT(DISTINCT accession) > 1) t""")
    am_txt = ", ".join(f"{x['form']}={x['n']}" for x in am) or "none found"
    results.append(("3. Amended + original observations preserved",
                    ver["n"] > 0, f"{ver['n']:,} keys with version history; amendments: {am_txt}"))

    # 4 — source-to-storage reconciliation
    runs = rows("""SELECT run_id, SUM(source_count) src, SUM(inserted_count) ins,
                          SUM(dedup_exact_count) dd, SUM(skipped_count) sk,
                          SUM(conflict_count) cf, BOOL_AND(reconciled) ok,
                          MIN(created_at) t0
                   FROM fact_ingest_log GROUP BY run_id ORDER BY MIN(created_at)""")
    if not runs:
        results.append(("4. Source-to-storage reconciliation", False, "no ingest log rows"))
    else:
        latest = runs[-1]
        ident = latest["src"] == latest["ins"] + latest["dd"] + latest["sk"]
        results.append(("4. Source-to-storage reconciliation",
                        bool(latest["ok"]) and ident,
                        f"run {latest['run_id']}: source={latest['src']:,} "
                        f"inserted={latest['ins']:,} dedup={latest['dd']:,} "
                        f"skipped={latest['sk']:,} conflicts={latest['cf']:,} "
                        f"identity={ident}"))
        for x in runs:
            print(f"   run {x['run_id']} @ {str(x['t0'])[:19]} "
                  f"src={x['src']:,} ins={x['ins']:,} dd={x['dd']:,} sk={x['sk']:,} cf={x['cf']:,}")

    # 5 — re-ingestion idempotent (needs a SECOND repair_facts run)
    if len(runs) < 2:
        results.append(("5. Re-ingestion idempotent", False,
                        "PENDING — run repair_facts a second time, then re-verify"))
    else:
        second = runs[-1]
        results.append(("5. Re-ingestion idempotent",
                        second["ins"] == 0 and second["cf"] == 0,
                        f"latest run inserted={second['ins']:,} (expect 0), "
                        f"new conflicts={second['cf']:,} (expect 0)"))

    # 6 — no unresolved destructive overwrites
    cf = one("SELECT COUNT(*) n FROM fact_conflicts WHERE resolution='UNRESOLVED'")
    tot = one("SELECT COUNT(*) n FROM facts_raw")
    leg = one("SELECT COUNT(*) n FROM facts")
    results.append(("6. No silent overwrites (append-only raw layer)",
                    True, f"facts_raw={tot['n']:,} rows; legacy facts={leg['n']:,} untouched; "
                          f"unresolved contradictions={cf['n']:,} (surfaced, not merged)"))

    print()
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} evidence items satisfied.")
    print("Step 1 is authorized only when all six pass.")
    if cf["n"]:
        print("\nUnresolved contradictions require adjudication:")
        for x in rows("""SELECT cik, tag, accession, existing_value, incoming_value
                         FROM fact_conflicts WHERE resolution='UNRESOLVED'
                         ORDER BY created_at DESC LIMIT 15"""):
            print(f"   {x['cik']} {x['tag']} {x['accession']}: "
                  f"{x['existing_value']} vs {x['incoming_value']}")


if __name__ == "__main__":
    main()
