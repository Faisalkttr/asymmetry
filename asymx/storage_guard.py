"""Storage guard: turns the client's storage rules into code the pipeline obeys.

THRESHOLDS ARE DECIMAL BYTES (1 MB = 1,000,000 bytes), the stricter reading, until the client
states the unit in writing. The convention before 47bd6c1 was decimal as well. In MiB (the unit
pg_size_pretty prints) the lines are 762.9 MiB and 810.6 MiB.
  >= 800 MB  -> nonessential backfills stop
  >= 850 MB  -> bulk ingestion (promotions, facts refresh) is suspended
Every message prints bytes, MB and MiB together with a UTC timestamp, so no figure is ambiguous.
Immutable point-in-time history is never deleted by this module; it only REFUSES to grow.
"""
import os
from datetime import datetime, timezone

MIB = 1024 * 1024
STOP_BACKFILL_BYTES = 800_000_000
SUSPEND_BULK_BYTES = 850_000_000
MONITOR_BYTES = 750_000_000
CAPACITY_BYTES = int((os.environ.get("NEON_CAPACITY_BYTES") or "1000000000").strip())
# MiB equivalents, for display only
STOP_BACKFILL_MIB = STOP_BACKFILL_BYTES / MIB
SUSPEND_BULK_MIB = SUSPEND_BULK_BYTES / MIB
MONITOR_MIB = MONITOR_BYTES / MIB
CAPACITY_MIB = CAPACITY_BYTES / MIB


def describe(b, now=None):
    t = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{int(b):,} bytes = {b/1e6:,.1f} MB = {b/MIB:,.1f} MiB at {t}"


def level(db_bytes):
    if db_bytes >= SUSPEND_BULK_BYTES: return "SUSPEND_BULK_INGESTION"
    if db_bytes >= STOP_BACKFILL_BYTES: return "STOP_NONESSENTIAL_BACKFILL"
    if db_bytes >= MONITOR_BYTES: return "DAILY_MONITORING"
    return "NORMAL"


def db_bytes(dsn):
    from asymx import store
    with store.conn(dsn) as c:
        return c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]


def allowed(db_b, purpose):
    """purpose: 'bulk' (daily promotions / facts refresh) or 'backfill' (nonessential)."""
    return db_b < (SUSPEND_BULK_BYTES if purpose == "bulk" else STOP_BACKFILL_BYTES)


def check(dsn, purpose, what=""):
    """Returns True when growth is allowed. Always prints one line with bytes, MB, MiB, time."""
    b = db_bytes(dsn)
    ok = allowed(b, purpose)
    lim = SUSPEND_BULK_BYTES if purpose == "bulk" else STOP_BACKFILL_BYTES
    if ok:
        print(f"STORAGE GUARD ok: {what or purpose} · {describe(b)} · limit {lim/1e6:,.0f} MB ({level(b)})")
    else:
        print(f"STORAGE GUARD: {what or purpose} blocked — {describe(b)} >= limit {lim/1e6:,.0f} MB "
              f"({level(b)}). Nothing deleted; growth refused.")
    return ok
