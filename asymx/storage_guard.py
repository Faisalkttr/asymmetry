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


def _limit(purpose):
    # 'exception' = the client's one-off permission (16 Dec 2026, quality-tag backfill): it may
    # run past the 800 MB backfill line but never past the 850 MB hard stop.
    return STOP_BACKFILL_BYTES if purpose == "backfill" else SUSPEND_BULK_BYTES


def allowed(db_b, purpose):
    """purpose: 'bulk' (daily promotions / facts refresh), 'backfill' (nonessential) or
    'exception' (the named one-off; hard stop = the 850 MB suspend line)."""
    return db_b < _limit(purpose)


def neon_reading(env=None):
    """Neon's own logical-size figure, as read from the Console and supplied by a person in
    NEON_LOGICAL_SIZE_BYTES (decimal bytes). None if not supplied. A malformed or non-positive
    value raises: silently ignoring it would let the guard run on the smaller figure."""
    e = os.environ if env is None else env
    raw = (e.get("NEON_LOGICAL_SIZE_BYTES") or "").strip().replace(",", "")
    if not raw:
        return None
    try:
        v = int(raw)
    except ValueError:
        raise ValueError(f"NEON_LOGICAL_SIZE_BYTES is not an integer byte count: {raw!r}")
    if v <= 0:
        raise ValueError(f"NEON_LOGICAL_SIZE_BYTES must be positive, got {v}")
    return v


def usage(pg_bytes, neon_bytes=None):
    """D7 (client, 19 Dec): StorageUsage = max(Neon-reported, PostgreSQL-reported). The two
    measure different things and the larger governs every limit. With no Neon reading the
    PostgreSQL figure alone is used and the result says so, never implying both were checked."""
    pg = int(pg_bytes)
    if neon_bytes is None:
        return dict(bytes=pg, source="POSTGRESQL_ONLY", pg_bytes=pg, neon_bytes=None,
                    neon_supplied=False)
    nb = int(neon_bytes)
    return dict(bytes=max(pg, nb), source="NEON" if nb > pg else "POSTGRESQL",
                pg_bytes=pg, neon_bytes=nb, neon_supplied=True)


def headroom(u, purpose="bulk"):
    return _limit(purpose) - u["bytes"]


def check(dsn, purpose, what="", env=None):
    """Returns True when growth is allowed. Always prints one line with bytes, MB, MiB, time,
    both readings, which one governs, and the headroom to the limit."""
    pg = db_bytes(dsn)
    u = usage(pg, neon_reading(env))
    b = u["bytes"]
    ok = allowed(b, purpose)
    lim = _limit(purpose)
    if u["neon_supplied"]:
        src = (f"governing: {u['source']} (Neon {u['neon_bytes']/1e6:,.1f} MB, "
               f"PostgreSQL {u['pg_bytes']/1e6:,.1f} MB)")
    else:
        src = "governing: POSTGRESQL_ONLY (no Neon reading supplied; Neon may report more)"
    hr = f"headroom {headroom(u, purpose)/1e6:,.1f} MB"
    if ok:
        print(f"STORAGE GUARD ok: {what or purpose} · {describe(b)} · limit {lim/1e6:,.0f} MB "
              f"({level(b)}) · {src} · {hr}")
    else:
        print(f"STORAGE GUARD: {what or purpose} blocked — {describe(b)} >= limit {lim/1e6:,.0f} MB "
              f"({level(b)}) · {src}. Nothing deleted; growth refused.")
    return ok
