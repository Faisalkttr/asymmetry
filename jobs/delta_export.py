"""Delta export 197 rows + storage breakdown (ASYM-R4-DEC-INGEST-2027-01)."""
import os, sys, gzip, json, hashlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G
from asymx.snapshot import FACT_COLUMNS, _enc

conn = G.connect(os.environ["NEON_DSN_COMPACT"], row_factory=tuple_row, autocommit=True)
cur = conn.cursor()
rows = cur.execute(f"""SELECT {','.join(FACT_COLUMNS)} FROM facts_raw
  WHERE filed_at>'2026-12-17' AND filed_at<='2026-12-31' ORDER BY raw_fact_id""").fetchall()
os.makedirs("delta_snapshot/chunks", exist_ok=True)
path = "delta_snapshot/chunks/delta-000001.jsonl.gz"
with gzip.open(path, "wt") as fh:
    for r in rows:
        fh.write(json.dumps([_enc(c, v) for c, v in zip(FACT_COLUMNS, r)]) + "\n")
sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
json.dump({"snapshot_id": "snap-2026-12-31-delta", "rows": len(rows), "sha256": sha,
           "base_snapshot": "snap-2026-12-17-053629", "combined_rows": 1201567 + len(rows)},
          open("delta_snapshot/meta.json", "w"), indent=1)
print("DELTA EXPORT REPORT")
print("rows", len(rows), "sha256", sha)
for r in cur.execute("""SELECT relname, pg_total_relation_size(oid)/1e6,
    pg_relation_size(oid)/1e6, pg_indexes_size(oid)/1e6 FROM pg_class
    WHERE relnamespace='public'::regnamespace AND relkind='r'
    ORDER BY pg_total_relation_size(oid) DESC""").fetchall():
    print("table", r[0], f"total={float(r[1]):.2f} heap={float(r[2]):.2f} index={float(r[3]):.2f}")
print("db_size_mb", float(cur.execute("SELECT pg_database_size(current_database())/1e6").fetchone()[0]))
