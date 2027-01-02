"""Restore metadata columns + full companies into compact DB (R4 shadow)."""
import os, sys, gzip, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G

conn = G.connect(os.environ["NEON_DSN_COMPACT"], row_factory=tuple_row, autocommit=True)
cur = conn.cursor()
for col, typ in [("source_kind","TEXT"),("frame","TEXT"),("source_url","TEXT"),
                 ("source_context_hash","TEXT"),("ingested_at","TIMESTAMPTZ"),("run_id","TEXT")]:
    conn.execute(f"ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS {col} {typ}")
conn.execute("""CREATE TEMP TABLE meta(raw_fact_id BIGINT,source_kind TEXT,frame TEXT,
  source_url TEXT,source_context_hash TEXT,ingested_at TIMESTAMPTZ,run_id TEXT)""")
n = 0
with cur.copy("COPY meta FROM STDIN") as cp:
    for line in gzip.open(os.path.join(os.environ["META_DIR"],"facts_metadata.jsonl.gz"),"rt"):
        cp.write_row(json.loads(line)); n += 1
conn.execute("""UPDATE facts_raw f SET source_kind=m.source_kind,frame=m.frame,
  source_url=m.source_url,source_context_hash=m.source_context_hash,
  ingested_at=m.ingested_at,run_id=m.run_id FROM meta m WHERE m.raw_fact_id=f.raw_fact_id""")
conn.execute("CREATE INDEX IF NOT EXISTS fr_hash ON facts_raw(source_context_hash)")
# full companies
conn.execute("DELETE FROM companies")
cn = 0
with cur.copy("COPY companies(cik,ticker,name,sic,exchange,reporting_continuity,security_class,active) FROM STDIN") as cp:
    for line in gzip.open(os.path.join(os.environ["META_DIR"],"companies_full.jsonl.gz"),"rt"):
        cp.write_row(json.loads(line)); cn += 1
conn.execute("ANALYZE facts_raw")
print("METADATA RESTORE REPORT")
print("meta rows", n, "companies", cn)
print("hash_nulls", cur.execute("SELECT COUNT(*) FROM facts_raw WHERE source_context_hash IS NULL").fetchone()[0])
print("size_mb", float(cur.execute("SELECT pg_database_size(current_database())/1e6").fetchone()[0]))
