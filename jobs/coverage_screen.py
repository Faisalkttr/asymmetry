"""Coverage-mode screening — client condition 4.

Screens never-screened companies in md5(cik) order, not alphabetically.
Stage A/B only, so zero price credits:
  - rejected at A or B -> verdict saved (qualification_log + screen status)
  - passed A and B     -> left never-screened, so the daily job runs Stage C first
Verdicts are saved per company, so cancelling and re-running is safe.
Also repairs rows an earlier version marked 'SCREENED' without saving a verdict.
"""
import os, sys
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

EMPTY_B = ([], [], None, {})
EMPTY_C = ([], [], None, {})


def _save(dsn, res, today):
    universe.persist(dsn, res)
    store.set_screen(dsn, res.cik, res.status,
                     universe.review_days(res.status, res.reason_code), today)


def _requeue(dsn, cik):
    """Undo a verdict-less 'SCREENED' mark left by the earlier version."""
    with store.conn(dsn) as c:
        c.execute("""UPDATE companies SET screened_on=NULL, screen_status=NULL,
                     next_review_at=NULL WHERE cik=%s AND screen_status='SCREENED'""", (cik,))
        c.commit()


def screen_one(dsn, sec, r, today):
    """Returns 'rejected_a', 'rejected_b' or 'passed'."""
    sub = sec.submissions(r["cik"])
    raw_sic = sub.get("sic")
    if raw_sic:
        store.set_sic_many(dsn, [(str(raw_sic), r["cik"])])
    a = universe.stage_a(sub, r["ticker"], raw_sic or r["sic"], r["name"], today)
    if a[2]:
        _save(dsn, universe.assemble(r["cik"], today, a, EMPTY_B, EMPTY_C), today)
        return "rejected_a"
    b = universe.stage_b(sec.companyfacts(r["cik"]), today)
    if b[2]:
        _save(dsn, universe.assemble(r["cik"], today, a, b, EMPTY_C), today)
        return "rejected_b"
    _requeue(dsn, r["cik"])
    return "passed"


def main():
    sec = SEC(S.sec_ua)
    today = date.today()
    with store.conn(S.neon_dsn) as c:
        targets = c.execute("""
            SELECT cik, ticker, sic, name, exchange FROM companies
            WHERE NOT active AND (screened_on IS NULL OR screen_status='SCREENED')
            ORDER BY md5(cik)""").fetchall()

    print("=== COVERAGE MODE SCREENING ===")
    print(f"targets: {len(targets)} companies without a saved verdict, md5(cik) order")

    tally = {"rejected_a": 0, "rejected_b": 0, "passed": 0, "errors": 0}
    for i, r in enumerate(targets, 1):
        try:
            tally[screen_one(S.neon_dsn, sec, r, today)] += 1
        except Exception as e:
            tally["errors"] += 1
            print(f"  skipped {r['ticker']}: {type(e).__name__} {str(e)[:100]}")
        if i % 50 == 0:
            print(f"  {i}/{len(targets)} … {tally}")

    print("\n=== COVERAGE SCREEN COMPLETE ===")
    print(f"rejected at stage A: {tally['rejected_a']}")
    print(f"rejected at stage B: {tally['rejected_b']}")
    print(f"passed A+B, waiting for the daily price check: {tally['passed']}")
    print(f"errors (still unscreened): {tally['errors']}")


if __name__ == "__main__":
    main()
