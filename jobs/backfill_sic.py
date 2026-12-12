"""One-time SIC backfill. SEC-only — zero price credits.

Bootstrap seeded companies from the ticker file, which carries no SIC, and the old
promotion path never persisted it, so every active company had sic=NULL. This fills
active companies first, then as many inactive as the cap allows. Idempotent: it only
targets rows where sic IS NULL, so each run shrinks the remaining set.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.ingest.sec import SEC

CAP = int(os.environ.get("SIC_BACKFILL_CAP", "3000"))


def main():
    sec = SEC(S.sec_ua)
    with store.conn(S.neon_dsn) as c:
        targets = c.execute("""SELECT cik, ticker FROM companies
                               WHERE sic IS NULL
                               ORDER BY active DESC, ticker
                               LIMIT %s""", (CAP,)).fetchall()
    print(f"SIC backfill: {len(targets)} targets (active first), cap {CAP}")

    pairs, missing, errors = [], 0, 0
    for i, r in enumerate(targets, 1):
        try:
            sub = sec.submissions(r["cik"])
            sic = sub.get("sic")
            if sic:
                pairs.append((str(sic), r["cik"]))
            else:
                missing += 1
        except Exception as e:
            errors += 1
            if errors <= 10:
                print(f"  skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
            continue
        if i % 250 == 0:
            print(f"  progress {i}/{len(targets)} · {len(pairs)} sic captured")

    n = store.set_sic_many(S.neon_dsn, pairs)
    print(f"\nupdated {n} companies · {missing} submissions had no sic · {errors} errors")

    with store.conn(S.neon_dsn) as c:
        a_null = c.execute("SELECT COUNT(*) n FROM companies WHERE active AND sic IS NULL").fetchone()["n"]
        a_tot = c.execute("SELECT COUNT(*) n FROM companies WHERE active").fetchone()["n"]
        i_null = c.execute("SELECT COUNT(*) n FROM companies WHERE NOT active AND sic IS NULL").fetchone()["n"]
        top = c.execute("""SELECT sic, COUNT(*) n FROM companies WHERE active AND sic IS NOT NULL
                           GROUP BY sic ORDER BY n DESC LIMIT 10""").fetchall()
    print(f"active with SIC: {a_tot - a_null}/{a_tot} · inactive still NULL: {i_null}")
    print("top active SIC codes: " + ", ".join(f"{t['sic']}×{t['n']}" for t in top))
    if a_null:
        print(f"\n{a_null} active companies still lack SIC — re-run backfill_sic "
              f"(they may be among the inactive-first remainder or errored).")


if __name__ == "__main__":
    main()