import os, sys, json, uuid
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, pit

REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")
SHARE_TAGS = ("CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding")
SHARE_UNITS = ("shares", "share")


def q(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def _median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _iso(v):
    return None if v is None else str(v)[:10]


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


def latest_revenue(sel, cik):
    """Latest quarter from quarterly_revenue (includes derived Q4) or raw facts.
    Both are compared, so stale quarterly rows cannot hide a newer filing."""
    rows = [dict(r, tag="quarterly_revenue") for r in _qr_rows(cik)]
    for t in REV_TAGS:
        rows += [dict(r, tag=t) for r in pit.series(sel, t)[0] if _is_quarter(r)]
    best = None
    for r in rows:
        key = (str(r["period_end"]), str(r["period_start"]))
        if best is None or key > (str(best["period_end"]), str(best["period_start"])):
            best = r
    return best


def latest_shares(sel):
    cands = [o for o in sel.values() if o.get("tag") in SHARE_TAGS]
    pref = [o for o in cands if str(o.get("unit")).lower() in SHARE_UNITS]
    pool = pref or cands
    if not pool:
        return None
    return max(pool, key=lambda o: (str(o["period_end"]),
                                    o.get("tag") == "CommonStockSharesOutstanding"))


def buckets():
    out = []
    out += [("restatement", r["cik"], r["ticker"]) for r in q("""
        SELECT c.cik, c.ticker FROM companies c JOIN facts_raw f ON f.cik=c.cik
        WHERE c.active AND f.form IN ('10-Q/A','10-K/A','10-KT/A')
        GROUP BY c.cik, c.ticker ORDER BY COUNT(DISTINCT f.accession) DESC LIMIT 8""")]
    out += [("nonstandard_period", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT c.cik, c.ticker FROM companies c JOIN facts_raw f ON f.cik=c.cik
        WHERE c.active AND f.period_start IS NOT NULL
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 75 AND 120
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 165 AND 200
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 245 AND 295
          AND (f.period_end - f.period_start + 1) NOT BETWEEN 350 AND 380
        LIMIT 5""")]
    out += [("financial_sector", r["cik"], r["ticker"]) for r in q("""
        SELECT cik, ticker FROM companies WHERE active AND sic >= '6000' AND sic <= '6499' LIMIT 4""")]
    out += [("permanent_reject_fpi", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT ON (q.cik) q.cik, c.ticker
        FROM qualification_log q JOIN companies c ON c.cik=q.cik
        WHERE q.status='INELIGIBLE' AND q.reason_code='FOREIGN_PRIVATE_ISSUER' AND NOT c.active
        ORDER BY q.cik, q.id DESC LIMIT 2""")]
    out += [("permanent_reject_other", r["cik"], r["ticker"]) for r in q("""
        SELECT DISTINCT ON (q.cik) q.cik, c.ticker
        FROM qualification_log q JOIN companies c ON c.cik=q.cik
        WHERE q.status='INELIGIBLE' AND q.reason_code IN ('BLANK_CHECK','FUND_OR_CEF') AND NOT c.active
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
    for t in REV_TAGS:
        anomalies += pit.period_anomalies(sel, t)
    rev = latest_revenue(sel, cik)
    sh = latest_shares(sel)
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
        decision={k: (_iso(v) if k == "as_of" else v) for k, v in (log[0] or {}).items()},
        facts=dict(rows=facts["n"], distinct_accessions=facts["a"], amendments=amd),
        anomalies=anomalies[:4],
        revenue=None if not rev else dict(
            value=str(rev["value"]), start=_iso(rev["period_start"]), end=_iso(rev["period_end"]),
            accession=rev["accession"], filed=_iso(rev["filed_at"]), tag=rev["tag"]),
        shares=None if not sh else dict(
            value=str(sh["value"]), as_of=_iso(sh["period_end"]),
            unit=sh.get("unit"), accession=sh["accession"], tag=sh.get("tag")),
        price=price, median_dv_60d=round(_median(dv)) if dv else None,
        market_cap=round(cap) if cap else None)


def main():
    run_id = uuid.uuid4().hex[:12]
    seen, picks = set(), []
    for bucket, cik, ticker in buckets():
        if cik in seen:
            continue
        seen.add(cik); picks.append((bucket, cik, ticker))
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

    rows_out, insert_rows = [], []
    for bucket, cik, ticker in picks:
        ev = evidence(cik)
        dec = ev["decision"] or {}
        rows_out.append(dict(
            cik=cik, ticker=ticker, bucket=bucket, sic=ev["company"].get("sic"),
            active=ev["company"].get("active"), pipeline_status=dec.get("status"),
            pipeline_reason=dec.get("reason_code"), continuity=ev["company"].get("reporting_continuity"),
            n_facts=ev["facts"]["rows"], n_amendments=ev["facts"]["amendments"],
            n_anomalies=len(ev["anomalies"]),
            latest_revenue=ev["revenue"]["value"] if ev["revenue"] else None,
            revenue_period=ev["revenue"]["end"] if ev["revenue"] else None,
            revenue_tag=ev["revenue"]["tag"] if ev["revenue"] else None,
            revenue_accession=ev["revenue"]["accession"] if ev["revenue"] else None,
            shares=ev["shares"]["value"] if ev["shares"] else None,
            shares_unit=ev["shares"]["unit"] if ev["shares"] else None,
            price=ev["price"], median_dv_60d=ev["median_dv_60d"], market_cap=ev["market_cap"]))
        insert_rows.append((run_id, bucket, cik, ticker, json.dumps(ev, default=str),
                            dec.get("status"), dec.get("reason_code"),
                            ev["company"].get("reporting_continuity"),
                            ev["revenue"]["value"] if ev["revenue"] else None,
                            ev["revenue"]["end"] if ev["revenue"] else None,
                            ev["revenue"]["tag"] if ev["revenue"] else None))
        print(f"--- {ticker} [{bucket}] sic={ev['company'].get('sic')} active={ev['company'].get('active')}")
        print(f"    decision: {dec.get('status')} / {dec.get('reason_code')} as_of={dec.get('as_of')}")
        print(f"    continuity: {ev['company'].get('reporting_continuity')} op_start={ev['company'].get('operating_start_q')}")
        print(f"    facts={ev['facts']['rows']} accessions={ev['facts']['distinct_accessions']} amendments={ev['facts']['amendments']} anomalies={len(ev['anomalies'])}")
        if ev["revenue"]:
            print(f"    revenue[{ev['revenue']['tag']}] {ev['revenue']['value']} "
                  f"{ev['revenue']['start']}..{ev['revenue']['end']} via {ev['revenue']['accession']} filed {ev['revenue']['filed']}")
        if ev["shares"]:
            print(f"    shares {ev['shares']['value']} unit={ev['shares']['unit']} "
                  f"tag={ev['shares']['tag']} as_of {ev['shares']['as_of']}")
        print(f"    price={ev['price']} medDV60={ev['median_dv_60d']} cap={ev['market_cap']}\n")

    with store.conn(S.neon_dsn) as c:
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO golden_set(run_id,bucket,cik,ticker,evidence_json,
                               pipeline_status,pipeline_reason,continuity,
                               pipeline_revenue,pipeline_period_end,revenue_tag)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", insert_rows)
        c.commit()

    hdr = ["cik", "ticker", "bucket", "sic", "active", "pipeline_status", "pipeline_reason",
           "continuity", "n_facts", "n_amendments", "n_anomalies", "latest_revenue",
           "revenue_period", "revenue_tag", "revenue_accession", "shares", "shares_unit",
           "price", "median_dv_60d", "market_cap"]
    print(",".join(hdr))
    for r in rows_out:
        print(",".join("" if r[h] is None else str(r[h]) for h in hdr))


if __name__ == "__main__":
    main()
