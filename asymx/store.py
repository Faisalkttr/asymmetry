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
    """pairs = [(sic, cik), ...]. SEC submissions SIC is authoritative and current;
    overwriting an older value is correct (companies do change SIC)."""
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

def insert_facts(dsn, rows):
    if not rows:
        return 0
    with conn(dsn) as c:
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO facts(cik,tag,val,unit,period_end,fy,fp,form,
                               accession,filed,source_url,kind,confidence)
                               VALUES(%(cik)s,%(tag)s,%(val)s,%(unit)s,%(period_end)s,%(fy)s,
                               %(fp)s,%(form)s,%(accession)s,%(filed)s,%(source_url)s,
                               %(kind)s,%(confidence)s)
                               ON CONFLICT (cik, tag, period_end, fp, accession) DO UPDATE
                               SET val=EXCLUDED.val, filed=EXCLUDED.filed,
                                   kind=EXCLUDED.kind, confidence=EXCLUDED.confidence""", rows)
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
        for t in ("companies", "facts", "filings"):
            out[t] = c.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
        out["universe"] = c.execute("SELECT COUNT(*) n FROM companies WHERE active").fetchone()["n"]
        return out