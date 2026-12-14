"""Provenance reconciliation — a Phase 1 acceptance gate.

Samples 50 stored facts (25 headline 'latest revenue' + 25 random) and emits, for
each, the EDGAR filing link a human opens to confirm the value matches the source.
Machine-checks what is checkable (accession format, filed date, value present).
DB-only. Zero credits.

Fix 5: headline query prefers `Revenues` tag to eliminate the GOGO instant-fact risk.
"""
import os, sys, csv, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

REV = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")
_ACCN = re.compile(r"^\d{10}-\d{2}-\d{6}$")


def edgar_url(cik, accession):
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{accession}-index.htm")


def machine_check(r):
    p = []
    if not _ACCN.match(r.get("accession") or ""):
        p.append("bad_accession")
    if not r.get("filed_at"):
        p.append("missing_filed_at")
    if r.get("value") is None:
        p.append("missing_value")
    if r.get("sample") == "headline" and not r.get("period_start"):
        p.append("instant_fact_as_revenue")
    return p


def main():
    with store.conn(S.neon_dsn) as c:
        headline = c.execute("""
            WITH act AS (SELECT cik FROM companies WHERE active ORDER BY random() LIMIT 25)
            SELECT DISTINCT ON (f.cik) f.cik, co.ticker, f.tag, f.value, f.unit,
                   f.period_end, f.period_start, f.form, f.accession, f.filed_at
            FROM facts_raw f JOIN act ON act.cik = f.cik
            JOIN companies co ON co.cik = f.cik
            WHERE f.tag = ANY(%s)
              AND f.accession IS NOT NULL
              AND f.period_start IS NOT NULL
              AND (f.period_end - f.period_start + 1) BETWEEN 75 AND 120
            ORDER BY f.cik, f.period_end DESC, (f.tag <> 'Revenues'), f.filed_at DESC""", (list(REV),)).fetchall()
        rand = c.execute("""
            SELECT f.cik, co.ticker, f.tag, f.value, f.unit, f.period_end, f.period_start,
                   f.form, f.accession, f.filed_at
            FROM facts_raw f JOIN companies co ON co.cik = f.cik
            WHERE f.accession IS NOT NULL
            ORDER BY random() LIMIT 25""").fetchall()

    rows = [dict(r, sample="headline") for r in headline] + \
           [dict(r, sample="random") for r in rand]
    out, fails = [], []
    for r in rows:
        probs = machine_check(r)
        out.append({**r, "edgar_url": edgar_url(r["cik"], r["accession"]),
                    "machine_check": ",".join(probs) or "ok"})
        if probs:
            fails.append((r["ticker"], probs))

    fn = "provenance_sample.csv"
    with open(fn, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)

    print(f"sampled {len(out)} facts -> {fn}")
    print(f"machine-check: {len(out)-len(fails)} ok / {len(fails)} flagged")
    for t, p in fails:
        print(f"  FLAG {t}: {','.join(p)}")
    print("\nMANUAL STEP: open each edgar_url and confirm value/unit/period match the filing.")


if __name__ == "__main__":
    main()
