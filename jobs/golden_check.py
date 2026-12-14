"""Re-derive each adjudicated golden-set company; fail on drift.

Compares the stored value FOR THE ADJUDICATED PERIOD (not the latest quarter), so a
newer filing on a *different* period does not create false drift. quarterly_revenue
(labelled, possibly stale) and raw PIT observations (possibly amended) are reconciled
by filing date via pit.merge_observations, so a later amendment always wins for the
same period. A genuine restatement of an adjudicated figure produces DRIFT and a
non-zero exit code by design — that is the signal for a human to re-adjudicate.

golden_check is a verification job, not a push gate: schedule it after the pipeline
plus manual dispatch, so a legitimate restatement does not block unrelated commits.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from decimal import Decimal
from asymx.config import S
from asymx import store, pit

REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")


def _is_quarter(r):
    a = date.fromisoformat(str(r["period_start"])[:10])
    b = date.fromisoformat(str(r["period_end"])[:10])
    return 75 <= (b - a).days + 1 <= 120


def _candidates(cik):
    """Labelled quarters from quarterly_revenue plus raw PIT quarters, merged by
    filing date so an amendment always beats a stale derived row for the same period."""
    with store.conn(S.neon_dsn) as c:
        table = [dict(r, tag="quarterly_revenue") for r in c.execute(
            """SELECT revenue AS value, period_start, period_end, accession,
                      filed AS filed_at, source
               FROM quarterly_revenue
               WHERE cik=%s AND fiscal_quarter IS NOT NULL""", (cik,)).fetchall()]
    sel, _ = pit.facts_asof(S.neon_dsn, cik, date.today().isoformat())
    raw = [dict(r, tag=t) for t in REV_TAGS for r in pit.series(sel, t)[0] if _is_quarter(r)]
    return pit.merge_observations(table + raw)


def revenue_at(cik, period_end):
    """Value of the reconciled quarter whose period_end matches the adjudicated period."""
    for r in _candidates(cik):
        if str(r["period_end"]) == str(period_end):
            return r
    return None


def latest_revenue(cik):
    return max(_candidates(cik),
               key=lambda r: (str(r["period_end"]), str(r["period_start"])), default=None)


def main():
    with store.conn(S.neon_dsn) as c:
        rows = c.execute("""SELECT cik, ticker, bucket, verdict, expected_status,
                                   expected_continuity, expected_revenue, expected_period_end,
                                   note FROM golden_set WHERE verdict IS NOT NULL""").fetchall()
        pending = c.execute("SELECT COUNT(*) n FROM golden_set WHERE verdict IS NULL").fetchone()["n"]
    if not rows:
        print(f"golden_check: no adjudicated rows yet ({pending} awaiting verdicts).")
        return

    bad = unspec = 0
    for r in rows:
        with store.conn(S.neon_dsn) as c:
            st = c.execute("""SELECT status FROM qualification_log WHERE cik=%s
                              ORDER BY id DESC LIMIT 1""", (r["cik"],)).fetchone()
            cc = c.execute("SELECT reporting_continuity FROM companies WHERE cik=%s",
                           (r["cik"],)).fetchone()
        cs = st["status"] if st else None
        ccv = cc["reporting_continuity"] if cc else None
        probs = []

        if r["expected_status"] not in (None, "") and r["expected_status"] != cs:
            probs.append(f"status {cs} != expected {r['expected_status']}")
        if r["expected_continuity"] not in (None, "") and r["expected_continuity"] != ccv:
            probs.append(f"continuity {ccv} != expected {r['expected_continuity']}")

        if r["expected_revenue"] is not None:
            at = revenue_at(r["cik"], r["expected_period_end"])
            if at is None:
                probs.append(f"no quarter row for expected period {r['expected_period_end']}")
            elif Decimal(str(at["value"])) != Decimal(str(r["expected_revenue"])):
                prov = (f"tag={at.get('tag')} accn={at.get('accession')} "
                        f"filed={str(at.get('filed_at'))[:10]}")
                if at.get("source"):
                    prov += f" source={at['source']}"
                probs.append(f"value at {r['expected_period_end']} is {at['value']} ({prov}) "
                             f"!= adjudicated {r['expected_revenue']}")
            latest = latest_revenue(r["cik"])
            if latest is not None and r["expected_period_end"] not in (None, "") and \
                    str(latest["period_end"]) < str(r["expected_period_end"]):
                probs.append(f"latest quarter {latest['period_end']} is older than "
                             f"adjudicated period")
        else:
            unspec += 1

        if probs:
            bad += 1
            print(f"DRIFT {r['ticker']} [{r['bucket']}]: " + "; ".join(probs))

    print(f"golden_check: {len(rows)} adjudicated, {bad} drifted, "
          f"{unspec} with unspecified revenue, {pending} pending")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()