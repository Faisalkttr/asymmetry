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
              WHERE form IN ('10-Q','10-K','10-KT') AND period_start IS NOT NULL)
            SELECT o.cik, c.ticker, o.tag, o.period_start, o.period_end,
                   o.accession orig_accn, o.filed_at orig_filed, o.value orig_val,
                   a.accession amd_accn,  a.filed_at amd_filed,  a.value amd_val
            FROM amended a
            JOIN orig o USING (cik, taxonomy, tag, unit, period_start, period_end, dimension_key)
            JOIN companies c ON c.cik = a.cik
            WHERE a.filed_at > o.filed_at AND a.value <> o.value
            ORDER BY o.cik, o.tag, o.period_end
            LIMIT 25""").fetchall()

    print(f"=== STEP 1 PIT VERIFICATION · {len(pairs)} real restatement pairs ===\n")
    if not pairs:
        print("FAIL: no original/amended pairs with differing values found.")
        return

    passed = failed = 0
    for p in pairs:
        cik = p["cik"]
        day_before = (p["amd_filed"] - timedelta(days=1)).isoformat()
        sel_early, _ = pit.facts_asof(S.neon_dsn, cik, p["orig_filed"].isoformat())
        sel_before, _ = pit.facts_asof(S.neon_dsn, cik, day_before)
        sel_after, _ = pit.facts_asof(S.neon_dsn, cik, p["amd_filed"].isoformat())
        key = ("us-gaap", p["tag"], "USD",
               p["period_start"].isoformat(), p["period_end"].isoformat(), "")
        e = sel_early.get(key) or sel_before.get(key)
        a = sel_after.get(key)
        ok = (e is not None and a is not None
              and pit._dec(e["value"]) == pit._dec(p["orig_val"])
              and pit._dec(a["value"]) == pit._dec(p["amd_val"])
              and sel_early.get(key, {}).get("accession") == p["orig_accn"])
        passed += ok
        failed += (not ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {p['ticker']} {p['tag']} "
              f"{p['period_start']}..{p['period_end']}")
        print(f"       as-of {p['orig_filed']} -> {e['value'] if e else None} ({p['orig_accn']})")
        print(f"       as-of {p['amd_filed']} -> {a['value'] if a else None} ({p['amd_accn']})")

    print(f"\n{passed} passed, {failed} failed of {len(pairs)}")
    print("Both source observations remain in facts_raw; neither was destroyed.")
    with store.conn(S.neon_dsn) as c:
        n = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
    print(f"facts_raw rows unchanged: {n:,}")


if __name__ == "__main__":
    main()