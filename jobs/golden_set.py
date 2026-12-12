"""Golden set: 25 adversarially-stratified companies for manual adjudication.

DB-only — zero SEC calls, zero price credits, fully reproducible in CI.
Buckets are chosen to stress the logic, not to estimate a population error rate.
"""
import os, sys, json, uuid, statistics
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, pit

REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")


def q(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def _median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def buckets():
    out = []
    out += [("restatement", r["cik"], r["ticker"]) for r in q("""
        SELECT c.cik, c.ticker FROM companies c JOIN facts_raw f ON f.cik=c.cik
        WHERE c.active AND f.form IN ('10-Q/A','10-K/A','10-KT/A')
        GROUP BY c.cik, c.ticker ORDER BY COUNT(DISTINCT f.accession) DESC LIMIT 8""")]
    out += [("nonstandard_period", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT c.cik, c.ticker FROM companies c JOIN facts_raw f ON f.cik=c.cik
        WHERE c.active AND f.period_start IS NOT NULL
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 75 AND 105
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 165 AND 200
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 255 AND 295
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 350 AND 380
        LIMIT 5""")]
    out += [("financial_sector", r["cik"], r["ticker"]) for r in q("""
        SELECT cik, ticker FROM companies
        WHERE active AND sic >= '6000' AND sic <= '6499' LIMIT 4""")]
    out += [("permanent_reject_fpi", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT ON (q.cik) q.cik, c.ticker
        FROM qualification_log q JOIN companies c ON c.cik=q.cik
        WHERE q.status='INELIGIBLE' AND q.reason_code='FOREIGN_PRIVATE_ISSUER' AND NOT c.active
        ORDER BY q.cik, q.id DESC LIMIT 2""")]
    out += [("permanent_reject_other", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT ON (q.cik) q.cik, c.ticker
        FROM qualification_log q JOIN companies c ON c.cik=q.cik
        WHERE q.status='INELIGIBLE' AND q.reason_code IN ('BLANK_CHECK','FUND_OR_CEF')
          AND NOT c.active
        ORDER BY q.cik, q.id DESC LIMIT 2""")]
    return out


def evidence(cik):
    today = date.today().isoformat()
    comp = q("SELECT * FROM companies WHERE cik=%s", (cik,))[0]
    log = q("""SELECT status, reason_code, as_of FROM qualification_log
               WHERE cik=%s ORDER BY id DESC LIMIT 1""", (cik,))
    facts = q("SELECT COUNT(*) n, COUNT(DISTINCT accession) a FROM facts_raw WHERE cik=%s", (cik,))[0]
    amd = q("""SELECT COUNT(DISTINCT accession) n FROM facts_raw
               WHERE cik=%s AND form IN ('10-Q/A','10-K/A','10-KT/A')""", (cik,))[0]["n"]
    sel, _ = pit.facts_asof(S.neon_dsn, cik, today)
    anomalies = []
    rev = None
    for t in REV_TAGS:
        anomalies += pit.period_anomalies(sel, t)
        if rev is None:
            rows, _ = pit.series(sel, t)
            if rows:
                rev = rows[-1]
    sh = pit.latest_instant(sel, "CommonStockSharesOutstanding")
    px = q("""SELECT trade_date, close, volume FROM prices
              WHERE cik=%s ORDER BY trade_date DESC LIMIT 60""", (cik,))
    dv = [float(r["close"]) * float(r["volume"]) for r in px
          if float(r["volume"] or 0) > 0 and float(r["close"]) > 0]
    price = float(px[0]["close"]) if px else None
    cap = price * float(sh["value"]) if (price and sh) else None
    return dict(
        company={k: comp.get(k) for k in
                 ("cik", "ticker", "name", "sic", "exchange", "active",
                  "screen_status", "reporting_continuity", "operating_start_q")},
        decision=log[0] if log else None,
        facts=dict(rows=facts["n"], distinct_accessions=facts["a"], amendments=amd),
        anomalies=anomalies[:4],
        revenue=None if not rev else dict(value=str(rev["value"]), start=rev["period_start"],
                                          end=rev["period_end"], accession=rev["accession"],
                                          filed=str(rev["filed_at"])),
        shares=None if not sh else dict(value=str(sh["value"]), as_of=str(sh["period_end"]),
                                        accession=sh["accession"]),
        price=price, median_dv_60d=round(_median(dv)) if dv else None,
        market_cap=round(cap) if cap else None)


def main():
    run_id = uuid.uuid4().hex[:12]
    seen, picks = set(), []
    for bucket, cik, ticker in buckets():
        if cik in seen:
            continue
        seen.add(cik); picks.append((bucket, cik, ticker))
    # top up to 25 from active, smallest first by ticker
    if len(picks) < 25:
        for r in q("SELECT cik, ticker FROM companies WHERE active ORDER BY ticker"):
            if r["cik"] not in seen:
                seen.add(r["cik"]); picks.append(("topup", r["cik"], r["ticker"]))
            if len(picks) >= 25:
                break
    picks = picks[:25]
    print(f"=== GOLDEN SET · run {run_id} · {len(picks)} companies ===\n")

    with store.conn(S.neon_dsn) as c:
        c.execute("DELETE FROM golden_set WHERE verdict IS NULL")
        c.commit()

    rows_out = []
    for bucket, cik, ticker in picks:
        ev = evidence(cik)
        dec = ev["decision"] or {}
        rows_out.append(dict(
            cik=cik, ticker=ticker, bucket=bucket,
            sic=ev["company"].get("sic"), active=ev["company"].get("active"),
            pipeline_status=dec.get("status"), pipeline_reason=dec.get("reason_code"),
            continuity=ev["company"].get("reporting_continuity"),
            n_facts=ev["facts"]["rows"], n_amendments=ev["facts"]["amendments"],
            n_anomalies=len(ev["anomalies"]),
            latest_revenue=ev["revenue"]["value"] if ev["revenue"] else None,
            revenue_period=ev["revenue"]["end"] if ev["revenue"] else None,
            revenue_accession=ev["revenue"]["accession"] if ev["revenue"] else None,
            shares=ev["shares"]["value"] if ev["shares"] else None,
            shares_as_of=ev["shares"]["as_of"] if ev["shares"] else None,
            price=ev["price"], median_dv_60d=ev["median_dv_60d"],
            market_cap=ev["market_cap"]))
        print(f"--- {ticker} [{bucket}] sic={ev['company'].get('sic')} "
              f"active={ev['company'].get('active')}")
        print(f"    decision: {dec.get('status')} / {dec.get('reason_code')} "
              f"as_of={dec.get('as_of')}")
        print(f"    continuity: {ev['company'].get('reporting_continuity')} "
              f"op_start={ev['company'].get('operating_start_q')}")
        print(f"    facts={ev['facts']['rows']} accessions={ev['facts']['distinct_accessions']} "
              f"amendments={ev['facts']['amendments']} anomalies={len(ev['anomalies'])}")
        if ev["revenue"]:
            print(f"    revenue {ev['revenue']['value']} {ev['revenue']['start']}.."
                  f"{ev['revenue']['end']} via {ev['revenue']['accession']} "
                  f"filed {ev['revenue']['filed']}")
        if ev["shares"]:
            print(f"    shares {ev['shares']['value']} as_of {ev['shares']['as_of']}")
        print(f"    price={ev['price']} medDV60={ev['median_dv_60d']} cap={ev['market_cap']}\n")

    with store.conn(S.neon_dsn) as c:
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO golden_set(run_id,bucket,cik,ticker,evidence_json,
                               pipeline_status,pipeline_reason,continuity)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                            [(run_id, r["bucket"], r["cik"], r["ticker"],
                              json.dumps(next(e for e in [evidence(r["cik"])])),
                              r["pipeline_status"], r["pipeline_reason"], r["continuity"])
                             for r in rows_out])
        c.commit()

    hdr = ["cik", "ticker", "bucket", "sic", "active", "pipeline_status", "pipeline_reason",
           "continuity", "n_facts", "n_amendments", "n_anomalies", "latest_revenue",
           "revenue_period", "revenue_accession", "shares", "shares_as_of", "price",
           "median_dv_60d", "market_cap"]
    print(",".join(hdr))
    for r in rows_out:
        print(",".join("" if r[h] is None else str(r[h]) for h in hdr))
    print(f"\nAdjudicate each: CORRECT / INCORRECT / NEEDS_REVIEW, with a note.")
    print("Verdicts are stored back into golden_set; golden_check then guards them in CI.")


if __name__ == "__main__":
    main()