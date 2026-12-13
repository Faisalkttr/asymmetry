"""Re-derive each adjudicated golden-set company; fail on drift.
Compares status, continuity, and latest revenue/period when expected values exist.
Blank expected fields are reported as unspecified, never silently skipped."""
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


def _qr_rows(cik):
    with store.conn(S.neon_dsn) as c:
        return c.execute("""SELECT revenue AS value, period_start, period_end,
                                   accession, filed AS filed_at, source
                            FROM quarterly_revenue
                            WHERE cik=%s AND fiscal_quarter IS NOT NULL""", (cik,)).fetchall()


def revenue_at(cik, period_end):
    for r in _qr_rows(cik):
        if str(r["period_end"]) == str(period_end):
            return r
    sel, _ = pit.facts_asof(S.neon_dsn, cik, date.today().isoformat())
    for t in REV_TAGS:
        for r in pit.series(sel, t)[0]:
            if str(r["period_end"]) == str(period_end) and _is_quarter(r):
                return r
    return None


def latest_revenue(cik):
    """Newest of quarterly_revenue and raw quarters; quarterly rows win ties."""
    rows = list(_qr_rows(cik))
    sel, _ = pit.facts_asof(S.neon_dsn, cik, date.today().isoformat())
    rows += [r for t in REV_TAGS for r in pit.series(sel, t)[0] if _is_quarter(r)]
    best = None
    for r in rows:
        key = (str(r["period_end"]), str(r["period_start"]))
        if best is None or key > (str(best["period_end"]), str(best["period_start"])):
            best = r
    return best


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
                probs.append(f"value at {r['expected_period_end']} is {at['value']} "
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
    print(f"golden_check: {len(rows)} adjudicated, {bad} drifted, {unspec} with unspecified revenue")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
