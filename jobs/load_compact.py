"""Load compact replacement DB from snapshot artifacts (R4 migration).
Env: NEON_DSN_COMPACT, SNAPSHOT_DIR, INACTIVE_DIR."""
import os, sys, gzip, json, glob
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G

DDL = """
CREATE TABLE IF NOT EXISTS facts_raw(raw_fact_id BIGINT PRIMARY KEY,cik TEXT,taxonomy TEXT,
tag TEXT,unit TEXT,value NUMERIC,decimals INT,period_start DATE,period_end DATE,fy INT,
fp TEXT,form TEXT,accession TEXT,filed_at DATE,dimension_key TEXT DEFAULT '',
quarantined BOOLEAN DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS companies(cik TEXT PRIMARY KEY,ticker TEXT,name TEXT,sic TEXT,
exchange TEXT,reporting_continuity TEXT,security_class TEXT,active BOOLEAN DEFAULT TRUE);
"""

def load_chunks(cur, pattern):
    n = 0
    for f in sorted(glob.glob(pattern)):
        with cur.copy("COPY facts_raw FROM STDIN") as cp:
            for line in gzip.open(f, "rt"):
                cp.write_row(json.loads(line)); n += 1
    return n

def main():
    conn = G.connect(os.environ["NEON_DSN_COMPACT"], row_factory=tuple_row, autocommit=True)
    conn.execute(DDL)
    cur = conn.cursor()
    existing = cur.execute("SELECT COUNT(*) FROM facts_raw").fetchone()[0]
    if existing:
        print(f"facts_raw already has {existing} rows, skipping load")
    else:
        a = load_chunks(cur, os.path.join(os.environ["SNAPSHOT_DIR"], "chunks/*.jsonl.gz"))
        b = load_chunks(cur, os.path.join(os.environ["INACTIVE_DIR"], "chunks/*.jsonl.gz"))
        print(f"loaded active={a} inactive={b}")
        comp = os.path.join(os.environ["SNAPSHOT_DIR"], "companies.jsonl.gz")
        cn = 0
        with cur.copy("COPY companies(cik,ticker,name,sic,exchange,reporting_continuity,security_class) FROM STDIN") as cp:
            for line in gzip.open(comp, "rt"):
                cp.write_row(json.loads(line)); cn += 1
        print(f"companies={cn}")
    conn.execute("CREATE INDEX IF NOT EXISTS fr_econ ON facts_raw(cik,tag,unit,period_end)")
    conn.execute("CREATE INDEX IF NOT EXISTS fr_pit ON facts_raw(cik,filed_at)")
    conn.execute("ANALYZE facts_raw")
    total = cur.execute("SELECT COUNT(*) FROM facts_raw").fetchone()[0]
    size = cur.execute("SELECT pg_total_relation_size('facts_raw')/1e6").fetchone()[0]
    print("COMPACT LOAD REPORT")
    print(f"facts_raw rows: {total} size_mb: {float(size):.1f}")

if __name__ == "__main__":
    main()
