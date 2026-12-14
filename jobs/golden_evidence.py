"""Golden-set evidence pack — the 11 pending adversarial companies.

For each company it shows:
  - what the ENGINE thinks (classification, continuity, latest quarters, revenue tag, TTM)
  - direct SEC links to the latest 10-Q / 10-K so a human can adjudicate
  - blank expected_* columns for the human verdict

DB-only, zero price credits, zero SEC calls. Uploads the CSV as a workflow artifact.
"""
import os, sys, csv
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from decimal import Decimal
from asymx.config import S
from asymx import store
from asymx.factors import _ttm_from_quarters, FactorPoint

TICKERS = ["CIFR", "HLF", "GCO", "GME", "FUBO",
           "CYTK", "FRHC", "CZFS", "CFFI", "DIA", "DSU"]

SECTOR = {"20": "Food", "28": "Chemicals/Pharma", "35": "Industrial/Machinery",
          "36": "Electronics", "37": "Transportation Eq", "38": "Instruments",
          "49": "Utilities", "50": "Wholesale", "51": "Wholesale", "52": "Retail-Bldg",
          "53": "Retail-General", "54": "Retail-Food", "56": "Retail-Apparel",
          "57": "Retail-Home", "58": "Eating/Drinking", "59": "Retail-Misc",
          "60": "Banks", "61": "Nondepository Credit", "62": "Securities/Brokers",
          "63": "Insurance", "64": "Insurance Agents", "67": "Holding Companies",
          "73": "Business Services", "78": "Movies/Entertainment", "79": "Amusement",
          "87": "Engineering/Services", "48": "Communications", "10": "Metals/Mining"}


def q(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def edgar_index(cik, accn):
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accn.replace('-', '')}/{accn}-index.htm")


def edgar_browse(cik, ftype="10-Q"):
    return (f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
            f"&CIK={int(cik)}&type={ftype}&dateb=&owner=include&count=10")


def main():
    with store.conn(S.neon_dsn) as c:
        comps = {r["ticker"]: dict(r) for r in c.execute(
            """SELECT cik, ticker, name, sic, exchange, active, reporting_continuity,
                      data_quality_flags FROM companies WHERE ticker = ANY(%s)""",
            (TICKERS,)).fetchall()}

    ciks = [comps[t]["cik"] for t in comps]
    verdict = {r["cik"]: dict(r) for r in q(
        """SELECT DISTINCT ON (cik) cik, status, stage, reason_code
           FROM qualification_log ORDER BY cik, id DESC""")} if False else {}
    # latest verdict per cik among our set
    verdict = {}
    for r in q("SELECT DISTINCT ON (cik) cik, status, stage, reason_code "
               "FROM qualification_log ORDER BY cik, id DESC"):
        verdict[r["cik"]] = dict(r)

    quarters = {}
    for r in q("""SELECT cik, fiscal_quarter, revenue, period_start, period_end,
                         accession, filed, source
                  FROM quarterly_revenue WHERE cik = ANY(%s) AND fiscal_quarter IS NOT NULL
                  ORDER BY cik, period_end DESC""", (ciks,)):
        quarters.setdefault(r["cik"], []).append(r)

    filings = {}
    for r in q("""SELECT DISTINCT ON (cik, form) cik, form, accession, filed_at
                  FROM facts_raw WHERE cik = ANY(%s) AND form IN ('10-Q','10-K')
                  ORDER BY cik, form, filed_at DESC""", (ciks,)):
        filings.setdefault(r["cik"], {})[r["form"]] = r

    shares = {}
    for r in q("""SELECT DISTINCT ON (cik) cik, value, period_end, filed_at
                  FROM facts_raw WHERE cik = ANY(%s)
                    AND tag = 'EntityCommonStockSharesOutstanding'
                  ORDER BY cik, period_end DESC""", (ciks,)):
        shares[r["cik"]] = r

    out = []
    for t in TICKERS:
        co = comps.get(t)
        if not co:
            out.append({"ticker": t, "note_hint": "NOT FOUND in companies table"})
            continue
        cik = co["cik"]
        v = verdict.get(cik, {})
        qs = quarters.get(cik, [])
        latest = qs[0] if qs else {}
        # TTM from the last 4 labelled quarters (production logic)
        ttm = None
        if len(qs) >= 4:
            fps = [FactorPoint(value=Decimal(str(x["revenue"])), unit="USD",
                               period_end=str(x["period_end"]),
                               period_start=str(x["period_start"])) for x in qs[:4]]
            ttm_point = _ttm_from_quarters(fps, "2026-12-14")
            ttm = ttm_point.value if ttm_point else None
        f = filings.get(cik, {})
        hint = ""
        if co["sic"] and co["sic"][:2] in ("60", "61", "62", "63", "64"):
            hint = "FINANCIAL — verify sector routing, total revenue concept"
        elif t in ("DIA", "DSU"):
            hint = "FUND/CEF — expect FUND_OR_CEF reject"
        out.append({
            "ticker": t, "cik": cik, "name": co["name"], "sic": co["sic"],
            "sector": SECTOR.get((co["sic"] or "")[:2], "?"), "exchange": co["exchange"],
            "active": co["active"],
            "engine_status": v.get("status"), "engine_stage": v.get("stage"),
            "engine_reason": v.get("reason_code"),
            "continuity": co["reporting_continuity"],
            "quality_flags": co["data_quality_flags"],
            "latest_q_value": latest.get("revenue"),
            "latest_q_period": latest.get("period_end"),
            "latest_q_source": latest.get("source"),
            "latest_q_accession": latest.get("accession"),
            "ttm_revenue": ttm,
            "shares": shares.get(cik, {}).get("value"),
            "link_10q": edgar_index(cik, f["10-Q"]["accession"]) if "10-Q" in f else edgar_browse(cik),
            "link_10k": edgar_index(cik, f["10-K"]["accession"]) if "10-K" in f else edgar_browse(cik, "10-K"),
            "note_hint": hint,
            "expected_status": "", "expected_revenue": "",
            "expected_period": "", "expected_note": "",
        })

    fn = "golden_evidence.csv"
    with open(fn, "w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)

    print(f"evidence pack -> {fn}  ({len(out)} companies)\n")
    for r in out:
        print(f"{r['ticker']:<6} SIC={r.get('sic')} {r.get('sector','?'):<20} "
              f"engine={r.get('engine_status')} / {r.get('engine_reason')}")
        print(f"       latest_q={r.get('latest_q_value')} "
              f"({r.get('latest_q_period')}, {r.get('latest_q_source')}) "
              f"ttm={r.get('ttm_revenue')}")
        if r.get("note_hint"):
            print(f"       hint: {r['note_hint']}")


if __name__ == "__main__":
    main()