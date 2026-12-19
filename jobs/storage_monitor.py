"""Storage capacity monitor — client condition B.

Measures actual heap / index / toast bytes and EXACT row counts per table, records
history so growth RATE is measured rather than assumed, and maps utilization to the
client's action thresholds. DB-only, zero credits.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from psycopg import sql
from asymx.config import S
from asymx import store

from asymx import storage_guard
MIB = storage_guard.MIB
CAPACITY_BYTES = storage_guard.CAPACITY_BYTES           # decimal bytes (see storage_guard)


def _level(pct):
    return storage_guard.level(pct / 100.0 * CAPACITY_BYTES)


def snapshot():
    with store.conn(S.neon_dsn) as c:
        db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]
        tabs = [dict(r) for r in c.execute("""
            SELECT relname AS name,
                   pg_relation_size(relid) AS heap,
                   pg_indexes_size(relid) AS idx,
                   COALESCE(pg_total_relation_size(relid)
                            - pg_relation_size(relid) - pg_indexes_size(relid), 0) AS toast,
                   pg_total_relation_size(relid) AS total
            FROM pg_catalog.pg_statio_user_tables
            ORDER BY pg_total_relation_size(relid) DESC""").fetchall()]
        for t in tabs:
            t["rows"] = c.execute(
                sql.SQL("SELECT COUNT(*) n FROM {}").format(sql.Identifier(t["name"]))
            ).fetchone()["n"]
    pct = round(100 * db / CAPACITY_BYTES, 1)
    lvl = storage_guard.level(db)
    return dict(db_bytes=db, pct=pct, action_level=lvl, per_table=tabs)


def main():
    s = snapshot()
    print(f"DB {storage_guard.describe(s['db_bytes'])} · capacity {CAPACITY_BYTES/1e6:,.0f} MB = {s['pct']}%  "
          f"-> {s['action_level']}")
    u = storage_guard.usage(s["db_bytes"], storage_guard.neon_reading())
    print(f"D7 StorageUsage = max(Neon, PostgreSQL): {u['bytes']/1e6:,.1f} MB governed by {u['source']}; "
          f"headroom to {storage_guard.SUSPEND_BULK_BYTES/1e6:,.0f} MB: "
          f"{storage_guard.headroom(u)/1e6:,.1f} MB"
          + ("" if u["neon_supplied"] else " (no Neon reading supplied: set NEON_LOGICAL_SIZE_BYTES)"))
    print(f"{'table':<24}{'heap MiB':>9}{'index MiB':>10}{'toast MiB':>10}"
          f"{'total MiB':>10}{'rows':>12}")
    for t in s["per_table"][:14]:
        print(f"{t['name']:<24}{t['heap']/MIB:>9.1f}{t['idx']/MIB:>10.1f}"
              f"{t['toast']/MIB:>10.1f}{t['total']/MIB:>10.1f}{t['rows']:>12,}")

    # fetch previous snapshot AND write the new one inside one connection
    with store.conn(S.neon_dsn) as c:
        prev = c.execute("""SELECT db_bytes, captured_at, per_table FROM storage_history
                            ORDER BY id DESC LIMIT 1""").fetchone()
        c.execute("""INSERT INTO storage_history(db_bytes, pct, action_level, per_table)
                     VALUES(%s,%s,%s,%s)""",
                  (s["db_bytes"], s["pct"], s["action_level"], json.dumps(s["per_table"])))
        c.commit()

    # everything below uses already-fetched data — no DB access after close
    if not prev:
        print("\nfirst snapshot — growth rate available from the next run")
        return

    d = s["db_bytes"] - prev["db_bytes"]
    print(f"\nchange since last snapshot ({str(prev['captured_at'])[:19]}): {d/MIB:+.2f} MiB")

    pt = prev["per_table"]
    if isinstance(pt, str):
        pt = json.loads(pt)
    pmap = {t["name"]: t["total"] for t in (pt or [])}
    growth = [(t["name"], t["total"] - pmap[t["name"]])
              for t in s["per_table"] if t["name"] in pmap]
    growth = [g for g in growth if g[1] != 0]
    growth.sort(key=lambda x: -abs(x[1]))
    if growth:
        print("\nper-table change (MEASURED growth vector — do not assume):")
        for name, delta in growth[:8]:
            print(f"  {name:<24}{delta/MIB:+9.2f} MiB")
    else:
        print("\nno per-table size change since last snapshot")


if __name__ == "__main__":
    main()
