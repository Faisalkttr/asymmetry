import psycopg
from psycopg.rows import dict_row

def conn(dsn):
    return psycopg.connect(dsn, row_factory=dict_row)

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

def upsert_filing(dsn, accession, cik, form, filed, url):
    with conn(dsn) as c:
        c.execute("""INSERT INTO filings(accession,cik,form,filed,url)
                     VALUES(%s,%s,%s,%s,%s) ON CONFLICT(accession) DO NOTHING""",
                  (accession, cik, form, filed, url))
        c.commit()

def counts(dsn):
    """facts count now reads facts_raw — the legacy lossy table no longer exists."""
    with conn(dsn) as c:
        out = {}
        out["companies"] = c.execute("SELECT COUNT(*) n FROM companies").fetchone()["n"]
        out["facts"] = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        out["filings"] = c.execute("SELECT COUNT(*) n FROM filings").fetchone()["n"]
        out["universe"] = c.execute("SELECT COUNT(*) n FROM companies WHERE active").fetchone()["n"]
        return out
