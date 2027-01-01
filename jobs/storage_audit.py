"""Read-only storage audit (client R4). No vacuum/reindex/drop/truncate/export."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

SQL = """
SELECT c.relname AS table_name,
  pg_relation_size(c.oid) AS heap_bytes,
  pg_indexes_size(c.oid) AS index_bytes,
  COALESCE(pg_total_relation_size(c.reltoastrelid),0) AS toast_bytes,
  pg_total_relation_size(c.oid) AS total_bytes,
  COALESCE(s.n_dead_tup,0) AS dead_tuples,
  COALESCE(s.n_live_tup,0) AS live_tuples
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
LEFT JOIN pg_stat_user_tables s ON s.relid=c.oid
WHERE n.nspname='public' AND c.relkind='r'
ORDER BY total_bytes DESC
"""
IDX_SQL = """
SELECT indexrelname, relname, idx_scan, pg_relation_size(indexrelid) AS index_bytes
FROM pg_stat_user_indexes ORDER BY index_bytes DESC
"""
COUNT_SQL = "SELECT COUNT(*) AS facts_raw_total FROM facts_raw"


def main():
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        rows = [dict(r) for r in c.execute(SQL).fetchall()]
        idx = [dict(r) for r in c.execute(IDX_SQL).fetchall()]
        total_facts = c.execute(COUNT_SQL).fetchone()["facts_raw_total"]
    print("STORAGE AUDIT REPORT")
    print(f"facts_raw_total_rows: {total_facts}")
    for r in rows:
        print(f"{r['table_name']}: total={r['total_bytes']/1e6:.2f}MB heap={r['heap_bytes']/1e6:.2f}MB "
              f"index={r['index_bytes']/1e6:.2f}MB toast={r['toast_bytes']/1e6:.2f}MB "
              f"live={r['live_tuples']} dead={r['dead_tuples']}")
    print("INDEX USAGE")
    for r in idx:
        print(f"{r['indexrelname']} on {r['relname']}: {r['index_bytes']/1e6:.2f}MB scans={r['idx_scan']}")
    with open("storage_audit.json", "w") as fh:
        json.dump({"facts_raw_total": int(total_facts), "tables": rows, "indexes": idx}, fh, default=str)


if __name__ == "__main__":
    main()
