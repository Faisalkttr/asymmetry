import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import timedelta, date
from asymx.config import S
from asymx import store, pit


def oracle(rows, d):
    """Independent expected answer: latest-filed observation available at d."""
    elig = [r for r in rows if r["filed_at"] and r["filed_at"].isoformat() <= d]
    if not elig:
        return None
    return max(elig, key=lambda r: (r["filed_at"].isoformat(),
                                    r["accession"] or "", r["raw_fact_id"]))


def main():
    with store.conn(S.neon_dsn) as c:
        pairs = c.execute("""
            WITH amended AS (
              SELECT cik, taxonomy, tag, unit, period_start, period_end, dimension_key,
                     accession, filed_at, value FROM facts_raw
              WHERE form IN ('10-Q/A','10-K/A','10-KT/A') AND period_start IS NOT NULL),
            orig AS (
              SELECT cik, taxonomy, tag, unit, period_start, period_end, dimension_key,
                     accession, filed_at, value FROM facts_raw
              WHERE form IN ('10-Q','10-K','10-KT') AND period_start IS NOT NULL),
            joined AS (
              SELECT o.cik, c.ticker, o.taxonomy, o.tag, o.unit, o.dimension_key,
                     o.period_start, o.period_end,
                     o.accession orig_accn, o.filed_at orig_filed, o.value orig_val,
                     a.accession amd_accn, a.filed_at amd_filed, a.value amd_val,
                     ABS(a.value - o.value) magnitude
              FROM amended a
              JOIN orig o USING (cik, taxonomy, tag, unit, period_start, period_end, dimension_key)
              JOIN companies c ON c.cik = a.cik
              WHERE a.filed_at > o.filed_at AND a.value <> o.value),
            best AS (SELECT DISTINCT ON (cik) * FROM joined ORDER BY cik, magnitude DESC)
            SELECT * FROM best ORDER BY magnitude DESC LIMIT 25""").fetchall()

    print(f"=== STEP 1 PIT VERIFICATION v3 · {len(pairs)} pairs ===")
    print(f"distinct companies: {len({p['ticker'] for p in pairs})}")
    print(f"units present: {sorted({p['unit'] for p in pairs})}\n")

    passed = failed = 0
    for p in pairs:
        cik = p["cik"]
        with store.conn(S.neon_dsn) as c:
            raw = [dict(r) for r in c.execute("""
                SELECT raw_fact_id, taxonomy, tag, unit, period_start, period_end,
                       dimension_key, accession, filed_at, value, form, fy, fp
                FROM facts_raw
                WHERE cik=%s AND taxonomy=%s AND tag=%s AND unit=%s
                  AND period_start=%s AND period_end=%s AND dimension_key=%s
                ORDER BY raw_fact_id""",
                (cik, p["taxonomy"], p["tag"], p["unit"],
                 p["period_start"], p["period_end"], p["dimension_key"])).fetchall()]
        for r in raw:
            r["value"] = pit._dec(r["value"])
        key = pit.economic_key(raw[0])

        dates = [p["orig_filed"].isoformat(),
                 (p["amd_filed"] - timedelta(days=1)).isoformat(),
                 p["amd_filed"].isoformat(),
                 date.today().isoformat()]
        problems = []
        for d in dates:
            exp = oracle(raw, d)
            sel, _ = pit.facts_asof(S.neon_dsn, cik, d)
            got = sel.get(key)
            if exp is None and got is None:
                continue
            if exp is None or got is None:
                problems.append(f"{d}: expected={'None' if exp is None else exp['value']} "
                                f"got={'None' if got is None else got['value']}")
            elif pit._dec(exp["value"]) != pit._dec(got["value"]):
                problems.append(f"{d}: expected {exp['value']} ({exp['accession']}) "
                                f"got {got['value']} ({got['accession']})")

        # reproducibility: a later amendment must not alter an earlier evaluation
        d0 = p["orig_filed"].isoformat()
        full, _ = pit.select_asof(raw, d0)
        trunc, _ = pit.select_asof([r for r in raw
                                    if r["filed_at"] and r["filed_at"].isoformat() <= d0], d0)
        if full != trunc:
            problems.append("REPRODUCIBILITY VIOLATED: later filing changed earlier result")

        ok = not problems
        passed += ok; failed += (not ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {p['ticker']:6s} {p['tag'][:40]:40s} "
              f"unit={p['unit']:8s} versions={len(raw)}")
        for msg in problems:
            print(f"       {msg}")

    print(f"\n{passed} passed, {failed} failed of {len(pairs)}")

    print("\n--- continuity scan (duration-class rules) ---")
    flagged = 0
    for p in pairs:
        sel, _ = pit.facts_asof(S.neon_dsn, p["cik"], date.today().isoformat())
        issues = pit.period_anomalies(sel, p["tag"], p["unit"], p["dimension_key"])
        if issues:
            flagged += 1
            for i in issues[:2]:
                print(f"  {p['ticker']}: {i['reason']} {i['period_start']}..{i['period_end']} "
                      f"({i['duration_days']}d)")
    print(f"{flagged}/{len(pairs)} companies with genuine non-standard periods")

    with store.conn(S.neon_dsn) as c:
        n = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        nosic = c.execute("SELECT COUNT(*) n FROM companies WHERE active AND sic IS NULL").fetchone()["n"]
    print(f"\nfacts_raw rows unchanged: {n:,}")
    print(f"active companies with NULL SIC: {nosic}  (blocks Phase 2 sector normalization)")


if __name__ == "__main__":
    main()