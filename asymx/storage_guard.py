"""Storage guard: turns the client's storage rules into code the pipeline obeys.

Units: MiB (1,048,576 bytes), the same unit as pg_size_pretty / pg_database_size queries.
  >= 800 MiB  -> nonessential backfills stop
  >= 850 MiB  -> bulk ingestion (promotions, facts refresh) is suspended
Immutable point-in-time history is never deleted by this module; it only REFUSES to grow.
"""
import os

MIB = 1024 * 1024
STOP_BACKFILL_MIB = 800
SUSPEND_BULK_MIB = 850
MONITOR_MIB = 750
CAPACITY_MIB = int((os.environ.get("NEON_CAPACITY_MIB") or "1000").strip())


def level(db_bytes):
    mib = db_bytes / MIB
    if mib >= SUSPEND_BULK_MIB: return "SUSPEND_BULK_INGESTION"
    if mib >= STOP_BACKFILL_MIB: return "STOP_NONESSENTIAL_BACKFILL"
    if mib >= MONITOR_MIB: return "DAILY_MONITORING"
    return "NORMAL"


def db_bytes(dsn):
    from asymx import store
    with store.conn(dsn) as c:
        return c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]


def allowed(db_b, purpose):
    """purpose: 'bulk' (daily promotions / facts refresh) or 'backfill' (nonessential)."""
    limit = SUSPEND_BULK_MIB if purpose == "bulk" else STOP_BACKFILL_MIB
    return db_b / MIB < limit


def check(dsn, purpose, what=""):
    """Returns True when growth is allowed. Prints a loud line when it is not."""
    b = db_bytes(dsn)
    ok = allowed(b, purpose)
    if not ok:
        lim = SUSPEND_BULK_MIB if purpose == "bulk" else STOP_BACKFILL_MIB
        print(f"STORAGE GUARD: {what or purpose} blocked — db {b/MIB:,.0f} MiB >= {lim} MiB "
              f"({level(b)}). Nothing deleted; growth refused.")
    return ok
