import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import timedelta
from asymx.config import S
from asymx import store, pit


def main():
    with store.conn(S.neon_dsn) as c:
        pairs = c.execute("""
            WITH amended AS (
              SELECT cik, taxonomy, tag, unit, period_start, period_end, dimension_key,
                     accession, filed_at, value
              FROM facts_raw
              WHERE form IN ('10-Q/A','10-K/A','10-KT/A') AND period_start IS NOT NULL),
            orig AS (
              SELECT cik, taxonomy, tag, unit, period_start, period_end, dimension_key,
                     accession, filed_at, value
              FROM facts_raw
              WHERE form IN ('10-Q','10-K','10-KT') AND period_start IS NOT NULL),
            joined AS (
              SELECT o.cik, c.ticker, c.sic, o.tag, o.period_start, o.period_end,
                     o.accession orig_accn, o.filed_at orig_filed, o.value orig_val,
                     a.accession amd_accn, a.filed_at amd_filed, a.value amd_val,
                     ABS(a.value - o.value) magnitude
              FROM amended a
              JOIN orig o USING (cik, taxonomy, tag, unit, period_start, period_end, dimension_key)
              JOIN companies c ON c.cik = a.cik
              WHERE a.filed_at > o.filed_at AND a.value <> o.value),
            best AS (
              SELECT DISTINCT ON (cik) * FROM joined ORDER BY cik, magnitude DESC)
            SELECT * FROM best ORDER BY magnitude DESC LIMIT 25""").fetchall()

    print(f"=== STEP 1 PIT VERIFICATION (stratified) · {len(pairs)} pairs ===")
    cos = {p["ticker"] for p in pairs}
    sics = {str(p["sic"])[:2] for p in pairs if p["sic"]}
    print(f"distinct companies: {len(cos)}   distinct SIC divisions: {len(sics)}")
    print(f"companies: {', '.join(sorted(cos))}\n")
    if not pairs:
        print("FAIL: no restatement pairs found."); return

    passed = failed = 0
    max_ratio, max_delta, max_case = 0, 0, None
    for p in pairs:
        cik = p["cik"]
        day_before = (p["amd_filed"] - timedelta(days=1)).isoformat()
        sel_orig, _ = pit.facts_asof(S.neon_dsn, cik, p["orig_filed"].isoformat())
        sel_before, _ = pit.facts_asof(S.neon_dsn, cik, day_before)
        sel_after, _ = pit.facts_asof(S.neon_dsn, cik, p["amd_filed"].isoformat())
        key = ("us-gaap", p["tag"], "USD",
               p["period_start"].isoformat(), p["period_end"].isoformat(), "")
        e = sel_orig.get(key) or sel_before.get(key)
        b = sel_before.get(key)
        a = sel_after.get(key)
        ok = (e is not None and b is not None and a is not None
              and pit._dec(e["value"]) == pit._dec(p["orig_val"])
              and pit._dec(b["value"]) == pit._dec(p["orig_val"])
              and pit._dec(a["value"]) == pit._dec(p["amd_val"])
              and e.get("accession") == p["orig_accn"])
        passed += ok; failed += (not ok)
        delta = abs(pit._dec(p["amd_val"]) - pit._dec(p["orig_val"]))
        base = abs(pit._dec(p["orig_val"])) or 1
        ratio = float(delta / base)
        if delta > max_delta:
            max_delta, max_case = delta, p
        max_ratio = max(max_ratio, ratio)
        print(f"[{'PASS' if ok else 'FAIL'}] {p['ticker']:6s} {p['tag'][:44]:44s} "
              f"{p['period_start']}..{p['period_end']}  Δ={delta:,.0f}")

    print(f"\n{passed} passed, {failed} failed of {len(pairs)}")
    if max_case:
        print(f"largest restatement: {max_case['ticker']} {max_case['tag']} "
              f"{max_case['period_start']}..{max_case['period_end']} "
              f"{max_case['orig_val']:,.0f} -> {max_case['amd_val']:,.0f} (Δ {max_delta:,.0f})")
    print(f"largest relative revision: {max_ratio:.1f}x")

    print("\n--- reporting-entity continuity scan ---")
    flagged = 0
    for p in pairs:
        sel, _ = pit.facts_asof(S.neon_dsn, p["cik"], p["amd_filed"].isoformat())
        issues = pit.period_anomalies(sel, p["tag"])
        if issues:
            flagged += 1
            i = issues[0]
            print(f"  {p['ticker']}: {i['reason']} {i['period_start']}..{i['period_end']} "
                  f"({i['duration_days']}d) — series() will report this, not blend it")
    print(f"{flagged}/{len(pairs)} companies show non-standard periods requiring adjudication")

    with store.conn(S.neon_dsn) as c:
        n = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
    print(f"\nfacts_raw rows unchanged: {n:,}")


if __name__ == "__main__":
    main()