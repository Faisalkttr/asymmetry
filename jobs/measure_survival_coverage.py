"""Dry-run coverage measurement for the Survival Risk Engine (Phase 2, Step 3A).

READ-ONLY: fetches SEC companyfacts for the active universe and reads table sizes.
Writes nothing to the database and does NOT change what the daily job ingests
(asymx/ingest/sec.py TAGS is deliberately untouched).

Reports, per tag group:
  - companies with any fact / a RECENT undimensioned fact (period_end within 15 months)
    / a recent dimensioned-only fact
  - debt-maturity schedule coverage: next-12-months AND year-two reported in the same
    filing and period, recent
  - rows each NEW tag would add (counted like raw_fact_rows: needs end, filed, numeric val)
  - storage estimate from the real bytes/row of facts_raw, against the 1,000 MB limit
Also covers tags already ingested (the engine depends on them) and candidate tags
not yet in the plan (splits, finance leases, interest variants, restricted cash).
"""
import os, sys, csv
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RECENT_DAYS = 455          # ~15 months
NEON_LIMIT_MB = 1000
MAT = "LongTermDebtMaturitiesRepaymentsOfPrincipal"
NEW_TAGS = [
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "ShortTermBorrowings", "ShortTermDebt", "LongTermDebt",
    "ConvertibleDebt", "ConvertibleNotesPayable",
    MAT + "InNextTwelveMonths", MAT + "InYearTwo", MAT + "InYearThree",
    MAT + "InYearFour", MAT + "InYearFive", MAT + "AfterYearFive",
]
EXISTING_TAGS = [
    "CashAndCashEquivalentsAtCarryingValue", "DebtCurrent", "LongTermDebtCurrent",
    "LongTermDebtNoncurrent", "InterestExpense", "OperatingIncomeLoss",
    "NetCashProvidedByUsedInOperatingActivities",
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding",
    "WeightedAverageNumberOfDilutedSharesOutstanding", "OperatingLeaseLiability",
]
CANDIDATE_TAGS = [      # not in the current plan: shown so the gap is visible
    "StockholdersEquityNoteStockSplitConversionRatio1", "StockIssuedDuringPeriodSharesNewIssues",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent",
    "InterestExpenseDebt", "RestrictedCashCurrent", "RestrictedCashNoncurrent",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
]
GROUPS = [("NEW", NEW_TAGS), ("EXISTING", EXISTING_TAGS), ("CANDIDATE", CANDIDATE_TAGS)]


def _entries(cf, tag):
    out = []
    for ns in ("us-gaap", "ifrs-full", "dei"):
        for unit, es in ((cf.get("facts", {}).get(ns, {}).get(tag) or {}).get("units") or {}).items():
            out += es
    return out


def _valid(e):
    """Same acceptance test as raw_fact_rows: end, filed and a numeric value."""
    if "end" not in e or "filed" not in e:
        return False
    try:
        float(e["val"])
    except Exception:
        return False
    return True


def _dim(e):
    return bool(e.get("dim") or e.get("dimensions"))


def tag_stats(cf, tag, today):
    ents = [e for e in _entries(cf, tag) if _valid(e)]
    cutoff = (today - timedelta(days=RECENT_DAYS)).isoformat()
    recent = [e for e in ents if e["end"] >= cutoff]
    return dict(rows=len(ents), ever=bool(ents),
                recent_plain=any(not _dim(e) for e in recent),
                recent_dim_only=bool(recent) and all(_dim(e) for e in recent))


def maturity_full(cf, today):
    """True if next-12-months AND year-two are reported undimensioned, recent, same filing+period."""
    cutoff = (today - timedelta(days=RECENT_DAYS)).isoformat()
    def keys(tag):
        return {(e.get("accn"), e["end"]) for e in _entries(cf, tag)
                if _valid(e) and not _dim(e) and e["end"] >= cutoff}
    return bool(keys(MAT + "InNextTwelveMonths") & keys(MAT + "InYearTwo"))


def company_coverage(cf, today):
    res = {t: tag_stats(cf, t, today) for _, tags in GROUPS for t in tags}
    res["_maturity_full"] = maturity_full(cf, today)
    return res


def storage_estimate(dsn):
    from asymx import store
    with store.conn(dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        n = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        b = c.execute("SELECT pg_total_relation_size('facts_raw') b").fetchone()["b"]
        d = c.execute("SELECT pg_database_size(current_database()) d").fetchone()["d"]
    return n, b, d


def main():
    from asymx.config import S
    from asymx import store
    from asymx.ingest.sec import SEC
    today = date.today()
    sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        active = c.execute("SELECT cik, ticker FROM companies WHERE active ORDER BY ticker").fetchall()
    n_fr, fr_bytes, db_bytes = storage_estimate(S.neon_dsn)

    print("=== SURVIVAL TAG COVERAGE (DRY RUN, READ-ONLY) ===")
    print(f"as of {today} · active companies: {len(active)} · recent = period_end within {RECENT_DAYS} days")

    agg = {t: dict(rows=0, ever=0, recent_plain=0, recent_dim_only=0)
           for _, tags in GROUPS for t in tags}
    maturity_full_n, errors, done = 0, 0, 0
    per_company = []
    for i, r in enumerate(active, 1):
        try:
            cov = company_coverage(sec.companyfacts(r["cik"]), today)
        except Exception as e:
            errors += 1
            print(f"  skipped {r['ticker']}: {type(e).__name__}")
            continue
        done += 1
        maturity_full_n += cov["_maturity_full"]
        for t, s in cov.items():
            if t == "_maturity_full":
                continue
            a = agg[t]
            a["rows"] += s["rows"]
            for k in ("ever", "recent_plain", "recent_dim_only"):
                a[k] += s[k]
        per_company.append(dict(ticker=r["ticker"], cik=r["cik"],
                                maturity_12_and_24_recent=cov["_maturity_full"],
                                **{t: cov[t]["recent_plain"] for _, tags in GROUPS for t in tags}))
        if i % 50 == 0:
            print(f"  {i}/{len(active)} processed...")

    new_rows = sum(agg[t]["rows"] for t in NEW_TAGS)
    cand_rows = sum(agg[t]["rows"] for t in CANDIDATE_TAGS)
    bpr = fr_bytes / n_fr if n_fr else 0
    add_mb = new_rows * bpr / 1e6
    cand_mb = cand_rows * bpr / 1e6
    db_mb = db_bytes / 1e6

    print("\n=== STORAGE ===")
    print(f"facts_raw now: {n_fr:,} rows, {fr_bytes/1e6:,.0f} MB incl. indexes -> {bpr:,.0f} bytes/row (measured)")
    print(f"database now: {db_mb:,.0f} MB of {NEON_LIMIT_MB} MB")
    print(f"14 NEW tags, active universe: +{new_rows:,} rows ≈ +{add_mb:,.0f} MB "
          f"-> {db_mb+add_mb:,.0f} MB ({NEON_LIMIT_MB-db_mb-add_mb:,.0f} MB headroom)")
    print(f"candidate tags (not in plan): +{cand_rows:,} rows ≈ +{cand_mb:,.0f} MB")
    print("note: rows counted as raw_fact_rows would; later promotions add to this.")

    print(f"\n=== DEBT MATURITY SCHEDULE ===")
    print(f"next-12-months AND year-two, undimensioned, same filing, recent: "
          f"{maturity_full_n}/{done} companies ({100*maturity_full_n/max(done,1):.0f}%)")
    print("every other company: 24-month maturity risk must stay UNKNOWN")

    print(f"\n=== TAG COVERAGE (companies out of {done}) ===")
    print(f"{'tag':<62}{'group':<10}{'ever':>6}{'recent':>8}{'dim-only':>9}{'rows':>9}")
    for g, tags in GROUPS:
        for t in tags:
            a = agg[t]
            print(f"{t[:61]:<62}{g:<10}{a['ever']:>6}{a['recent_plain']:>8}"
                  f"{a['recent_dim_only']:>9}{a['rows']:>9,}")
    print(f"\nerrors (not counted): {errors}")
    print("recent = undimensioned fact with period_end in window; dim-only = recent facts exist "
          "but only broken out by dimension (not usable as a company total)")

    with open("survival_coverage_by_company.csv", "w", newline="") as f:
        if per_company:
            w = csv.DictWriter(f, fieldnames=list(per_company[0].keys()))
            w.writeheader(); w.writerows(per_company)


if __name__ == "__main__":
    main()
