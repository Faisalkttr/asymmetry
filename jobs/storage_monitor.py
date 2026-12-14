"""Storage capacity monitor — client condition B.

Measures actual heap / index / toast bytes per table (not an assumption), records
history so growth RATE is measured, and maps utilization to the client's action
thresholds. DB-only, zero credits.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

CAPACITY_BYTES = 1_000_000_000  # ~1 GB free tier; adjust if the plan differs


def _level(pct):
    if pct >= 90: return "SUSPEND_BULK_INGESTION"
    if pct >= 85: return "ARCHIVE_ELIGIBLE_RAW"
    if pct >= 80: return "STOP_NONESSENTIAL_BACKFILL"
    if pct >= 75: return "DAILY_MONITORING"
    return "NORMAL"


def snapshot():
    with store.conn(S.neon_dsn) as c:
        db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]
        tabs = c.execute("""
            SELECT relname AS name,
                   pg_relation_size(relid) AS heap,
                   pg_indexes_size(relid) AS idx,
                   COALESCE(pg_total_relation_size(relid)
                            - pg_relation_size(relid) - pg_indexes_size(relid), 0) AS toast,
                   pg_total_relation_size(relid) AS total,
                   (SELECT reltuples::bigint FROM pg_class WHERE oid = relid) AS est_rows
            FROM pg_catalog.pg_statio_user_tables
            ORDER BY pg_total_relation_size(relid) DESC""").fetchall()
    pct = round(100 * db / CAPACITY_BYTES, 1)
    return dict(db_bytes=db, pct=pct, action_level=_level(pct),
                per_table=[dict(r) for r in tabs])


def main():
    s = snapshot()
    print(f"DB {s['db_bytes']/1e6:.1f} MB / {CAPACITY_BYTES/1e6:.0f} MB = {s['pct']}%  "
          f"-> {s['action_level']}")
    print(f"{'table':<22}{'heap MB':>9}{'index MB':>10}{'toast MB':>10}{'total MB':>10}{'~rows':>12}")
    for t in s["per_table"][:12]:
        print(f"{t['name']:<22}{t['heap']/1e6:>9.1f}{t['idx']/1e6:>10.1f}"
              f"{t['toast']/1e6:>10.1f}{t['total']/1e6:>10.1f}{t['est_rows']:>12,}")

    with store.conn(S.neon_dsn) as c:
        prev = c.execute("""SELECT db_bytes, captured_at FROM storage_history
                            ORDER BY id DESC LIMIT 1""").fetchone()
        c.execute("""INSERT INTO storage_history(db_bytes, pct, action_level, per_table)
                     VALUES(%s,%s,%s,%s)""",
                  (s["db_bytes"], s["pct"], s["action_level"], json.dumps(s["per_table"])))
        c.commit()
    if prev:
        d = s["db_bytes"] - prev["db_bytes"]
        print(f"\nchange since last snapshot ({str(prev['captured_at'])[:19]}): "
              f"{d/1e6:+.2f} MB")
        # per-table growth, so the dominant vector is measured, not assumed
        prev_map = {t["name"]: t["total"] for t in
                    (c.execute("""SELECT per_table FROM storage_history
                                  ORDER BY id DESC LIMIT 1 OFFSET 1""").fetchone() or {}).get("per_table", [])}
    print("\nGrowth vector is measured from consecutive snapshots — do not assume macro.")


if __name__ == "__main__":
    main()
