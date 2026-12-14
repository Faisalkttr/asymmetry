"""Rebuild quarterly_revenue + continuity under current quarterly.py logic.

SEC-only, zero price credits. Does NOT touch qualification_log or companies.active.
Per-company delete+insert is transactional; cancelling and re-running is safe.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, quarterly
from asymx.ingest.sec import SEC


def main():
    sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        targets = c.execute("""
            SELECT c.cik, c.ticker, c.reporting_continuity, c.data_quality_flags
            FROM companies c
            WHERE c.active OR EXISTS (SELECT 1 FROM quarterly_revenue q WHERE q.cik=c.cik)
            ORDER BY c.ticker""").fetchall()
        before = {r["cik"]: r["n"] for r in c.execute(
            "SELECT cik, COUNT(*) n FROM quarterly_revenue GROUP BY cik").fetchall()}
        b_rows = sum(before.values())
        b_q4 = c.execute(
            "SELECT COUNT(*) n FROM quarterly_revenue WHERE source='derived_Q4'").fetchone()["n"]

    print(f"rebuild_quarterly · {len(targets)} companies · SEC only, no price credits")
    print(f"before: {b_rows:,} rows · derived_Q4={b_q4:,}")

    dropped, cont_changes, flagged, errors = [], [], [], 0
    for i, r in enumerate(targets, 1):
        try:
            cf = sec.companyfacts(r["cik"])
            series = quarterly.quarterly_series(cf)
            n = store.write_quarterly(S.neon_dsn, r["cik"], series)
            status, flags = store.set_continuity(S.neon_dsn, r["cik"], series)
            if r["reporting_continuity"] and r["reporting_continuity"] != status:
                cont_changes.append(f"{r['ticker']}: {r['reporting_continuity']} -> {status}")
            if flags:
                flagged.append(f"{r['ticker']}: {flags}")
            b = before.get(r["cik"], 0)
            if n < b:
                dropped.append((r["ticker"], b, n))
            if i % 50 == 0:
                print(f"  {i}/{len(targets)} …")
        except Exception as e:
            errors += 1
            print(f"  skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")

    with store.conn(S.neon_dsn) as c:
        a_rows = c.execute("SELECT COUNT(*) n FROM quarterly_revenue").fetchone()["n"]
        a_q4 = c.execute(
            "SELECT COUNT(*) n FROM quarterly_revenue WHERE source='derived_Q4'").fetchone()["n"]
        disc = c.execute("""SELECT COUNT(*) n FROM companies
                            WHERE active AND reporting_continuity='unknown_discontinuity'""").fetchone()["n"]

    print("\n=== REBUILD RESULT ===")
    print(f"rows:       {b_rows:,} -> {a_rows:,}   (delta {a_rows - b_rows:+,})")
    print(f"derived_Q4: {b_q4:,} -> {a_q4:,}   (delta {a_q4 - b_q4:+,})")
    print(f"errors: {errors}")
    print(f"active still flagged unknown_discontinuity: {disc}")
    if flagged:
        print(f"\nMIXED_CONCEPT flags disclosed ({len(flagged)}):")
        for s in flagged[:25]:
            print("  " + s)
    if cont_changes:
        print(f"\ncontinuity changes ({len(cont_changes)}):")
        for s in cont_changes[:25]:
            print("  " + s)
    if dropped:
        dropped.sort(key=lambda x: x[1] - x[2], reverse=True)
        print(f"\ncompanies losing rows ({len(dropped)}):")
        for t, b, n in dropped[:25]:
            print(f"  {t}: {b} -> {n}")


if __name__ == "__main__":
    main()
