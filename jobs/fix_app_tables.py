import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G
with G.connect(os.environ['NEON_DSN_COMPACT'], row_factory=tuple_row) as c:
    c.execute("""CREATE OR REPLACE VIEW filings AS
      SELECT accession, cik, form, filed_at AS filed FROM
      (SELECT DISTINCT accession, cik, form, filed_at FROM facts_raw) s""")
    c.execute("""CREATE TABLE IF NOT EXISTS qualification_log
      (status text, stage text, reason_code text, as_of date)""")
    print('APP TABLES FIXED', c.execute("SELECT COUNT(*) FROM filings").fetchone())
