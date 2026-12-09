import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store
from asymx.ingest.sec import SEC
from asymx.ingest.fred import SERIES, observations

def main():
    assert S.neon_dsn, "Set NEON_DSN"
    store.init_schema(S.neon_dsn)
    sec = SEC(S.sec_ua)
    rows = [(str(cik), tkr, name, None, exch, False)
            for cik, name, tkr, exch in sec.tickers()
            if exch in ("NYSE", "Nasdaq") and tkr]
    with store.conn(S.neon_dsn) as c:
        with c.cursor() as cur:
            cur.executemany(
                """INSERT INTO companies(cik,ticker,name,sic,exchange,active)
                   VALUES(%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(cik) DO UPDATE SET ticker=EXCLUDED.ticker,
                   name=EXCLUDED.name, exchange=EXCLUDED.exchange""", rows)
        c.commit()
    for sid in SERIES:
        observations(sid, str(date.today()))
    print(f"Bootstrap done. Candidates seeded: {len(rows)}")
    print(store.counts(S.neon_dsn))

if __name__ == "__main__":
    main()
