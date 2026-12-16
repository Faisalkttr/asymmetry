"""Read-only storage report: where the bytes are, what an archival/repack would need.

Writes nothing (the transaction is read-only). All sizes in MiB (pg_size_pretty units).
Estimates for age buckets use the table's average bytes per row, so they are approximate:
treat the archival target as a measured ESTIMATE, not an exact figure.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, storage_guard
from asymx.ingest.sec import SURVIVAL_TAGS

MIB = storage_guard.MIB


def main():
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]
        print(f"DB {storage_guard.describe(db)} · level {storage_guard.level(db)}")
        print(f"headroom to 800 MB stop: {(storage_guard.STOP_BACKFILL_BYTES-db)/1e6:,.1f} MB "
              f"({(storage_guard.STOP_BACKFILL_BYTES-db)/MIB:,.1f} MiB) · "
              f"to 850 MB suspend: {(storage_guard.SUSPEND_BULK_BYTES-db)/1e6:,.1f} MB "
              f"({(storage_guard.SUSPEND_BULK_BYTES-db)/MIB:,.1f} MiB) · "
              f"to capacity: {(storage_guard.CAPACITY_BYTES-db)/1e6:,.1f} MB")

        print("\n== tables (heap / indexes / toast / live / dead rows) ==")
        for t in c.execute("""
            SELECT s.relname n, pg_relation_size(s.relid) heap, pg_indexes_size(s.relid) idx,
                   pg_total_relation_size(s.relid)-pg_relation_size(s.relid)-pg_indexes_size(s.relid) toast,
                   s.n_live_tup live, s.n_dead_tup dead
            FROM pg_stat_user_tables s ORDER BY pg_total_relation_size(s.relid) DESC LIMIT 12""").fetchall():
            dead_pct = 100.0 * t["dead"] / max(t["live"] + t["dead"], 1)
            print(f"{t['n']:<24}{t['heap']/MIB:>9.1f}{t['idx']/MIB:>10.1f}{t['toast']/MIB:>9.1f}"
                  f"{t['live']:>12,}{t['dead']:>10,}  dead {dead_pct:.1f}%")

        print("\n== facts_raw reusable space inside the heap ==")
        n_live = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        heap_b = c.execute("SELECT pg_relation_size('facts_raw') b").fetchone()["b"]
        w = c.execute("""SELECT COALESCE(SUM(avg_width),0)::bigint w FROM pg_stats
                         WHERE schemaname='public' AND tablename='facts_raw'""").fetchone()["w"]
        per_row = w + 24 + 4          # avg column bytes + tuple header + line pointer
        used = int(n_live * per_row / 0.9)   # 10% default fillfactor slack
        print(f"ESTIMATE from pg_stats: {n_live:,} live rows x ~{per_row} B (+10% slack) = "
              f"{used/MIB:,.1f} MiB needed vs heap {heap_b/MIB:,.1f} MiB "
              f"-> reusable about {max(heap_b-used,0)/MIB:,.1f} MiB (estimate, not measured)")
        try:
            c.execute("SAVEPOINT pst")
            r = c.execute("SELECT free_space, free_percent, dead_tuple_percent "
                          "FROM pgstattuple('facts_raw')").fetchone()
            print(f"MEASURED (pgstattuple): free {r['free_space']/MIB:,.1f} MiB "
                  f"({r['free_percent']:.1f}%) · dead {r['dead_tuple_percent']:.1f}%")
        except Exception as e:
            c.execute("ROLLBACK TO SAVEPOINT pst")
            print(f"pgstattuple not available ({type(e).__name__}); estimate only")

        print("\n== facts_raw indexes ==")
        idx = c.execute("""SELECT indexrelid::regclass::text n, pg_relation_size(indexrelid) b
                           FROM pg_stat_user_indexes WHERE relname='facts_raw' ORDER BY b DESC""").fetchall()
        for i in idx:
            print(f"{i['n']:<30}{i['b']/MIB:>9.1f} MiB")
        heap = c.execute("SELECT pg_relation_size('facts_raw') b").fetchone()["b"]
        idx_total = sum(i["b"] for i in idx)
        rows = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        per_row = (heap + idx_total) / max(rows, 1)
        print(f"facts_raw: {rows:,} rows · heap {heap/MIB:,.1f} + indexes {idx_total/MIB:,.1f} MiB "
              f"· {per_row:,.0f} bytes/row (heap+indexes)")

        print("\n== facts_raw by period_end year (estimated MiB at the average row cost) ==")
        tot_old = 0.0
        for r in c.execute("""SELECT EXTRACT(year FROM period_end)::int y, COUNT(*) n
                              FROM facts_raw GROUP BY 1 ORDER BY 1""").fetchall():
            est = r["n"] * per_row / MIB
            print(f"{r['y']}: {r['n']:>10,} rows  ~{est:>7.1f} MiB")
        print("\n== survival tags vs other tags ==")
        sv = c.execute("SELECT COUNT(*) n FROM facts_raw WHERE tag = ANY(%s)",
                       (sorted(SURVIVAL_TAGS),)).fetchone()["n"]
        print(f"survival tags: {sv:,} rows (~{sv*per_row/MIB:,.1f} MiB) · others: {rows-sv:,} rows")

        print("\n== what each remedy needs (temporary space) ==")
        biggest = idx[0]["b"] if idx else 0
        print(f"REINDEX CONCURRENTLY of the largest index: ~{biggest/MIB:,.0f} MiB free needed")
        print(f"pg_repack / VACUUM FULL of facts_raw: ~{(heap+idx_total)/MIB:,.0f} MiB free needed "
              f"(table + indexes rebuilt beside the old copy)")
        free = storage_guard.CAPACITY_BYTES - db
        print(f"free before the capacity limit: {free/1e6:,.0f} MB ({free/MIB:,.0f} MiB)")


if __name__ == "__main__":
    main()
