from asymx import egress_guard


def conn(dsn):
    """Every database connection goes through the egress guard (pause switch + byte meter)."""
    return egress_guard.connect(dsn)

def init_schema(dsn, path="sql/schema.sql"):
    with open(path) as f:
        sql = f.read()
    with conn(dsn) as c:
        c.execute(sql); c.commit()

def upsert_company(dsn, cik, ticker, name, sic, exchange, active=False):
    with conn(dsn) as c:
        c.execute("""INSERT INTO companies(cik,ticker,name,sic,exchange,active)
                     VALUES(%s,%s,%s,%s,%s,%s)
                     ON CONFLICT(cik) DO UPDATE SET ticker=EXCLUDED.ticker,
                     name=EXCLUDED.name, sic=EXCLUDED.sic, exchange=EXCLUDED.exchange""",
                  (cik, ticker, name, sic, exchange, active))
        c.commit()

def set_active(dsn, cik, active=True):
    with conn(dsn) as c:
        c.execute("UPDATE companies SET active=%s WHERE cik=%s", (active, cik))
        c.commit()

def set_sic_many(dsn, pairs):
    if not pairs:
        return 0
    with conn(dsn) as c:
        with c.cursor() as cur:
            cur.executemany("UPDATE companies SET sic=%s WHERE cik=%s", pairs)
        c.commit()
    return len(pairs)

def set_screen(dsn, cik, status, review_days, on_date):
    with conn(dsn) as c:
        c.execute("""UPDATE companies
                     SET screen_status=%s, screened_on=%s,
                         next_review_at=%s + (%s || ' days')::interval
                     WHERE cik=%s""",
                  (status, on_date, on_date, int(review_days), cik))
        c.commit()

def write_quarterly(dsn, cik, series):
    """Full replace per company. Key is (cik, period_start, period_end).
    Dedupe by period first: a trailing-12-month figure can yield the same quarter twice."""
    series = [s for s in series if s.get("value") is not None]
    series = list({(s["period_start"], s["period_end"]): s for s in series}.values())
    rows = [(cik, s.get("fiscal_year"), s.get("fiscal_quarter"), s["value"],
             s["period_start"], s["period_end"], s.get("accession"),
             s.get("filed"), s.get("source")) for s in series]
    if not rows:
        return 0
    with conn(dsn) as c:
        c.execute("DELETE FROM quarterly_revenue WHERE cik=%s", (cik,))
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO quarterly_revenue(cik,fiscal_year,fiscal_quarter,
                                 revenue,period_start,period_end,accession,filed,source)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
        c.commit()
    return len(rows)

def upsert_filing(dsn, accession, cik, form, filed, url):
    with conn(dsn) as c:
        c.execute("""INSERT INTO filings(accession,cik,form,filed,url)
                     VALUES(%s,%s,%s,%s,%s) ON CONFLICT(accession) DO NOTHING""",
                  (accession, cik, form, filed, url))
        c.commit()

def counts(dsn):
    with conn(dsn) as c:
        out = {}
        out["companies"] = c.execute("SELECT COUNT(*) n FROM companies").fetchone()["n"]
        out["facts"] = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        out["filings"] = c.execute("SELECT COUNT(*) n FROM filings").fetchone()["n"]
        out["universe"] = c.execute("SELECT COUNT(*) n FROM companies WHERE active").fetchone()["n"]
        return out

def set_continuity(dsn, cik, series):
    """Single owner of continuity + data-quality flags. Holes are not discontinuities."""
    from asymx import quarterly
    status, start, _ = quarterly.continuity(series)
    flags = ",".join(sorted({r["reason"] for r in series if r.get("reason")})) or None
    with conn(dsn) as c:
        c.execute("""UPDATE companies SET reporting_continuity=%s, operating_start_q=%s,
                     data_quality_flags=%s WHERE cik=%s""", (status, start, flags, cik))
        c.commit()
    return status, flags
