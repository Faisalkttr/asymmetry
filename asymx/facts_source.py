"""One interface for reading company facts: from a snapshot file, or from Neon.

Read-only jobs call open_source(). If FACTS_SNAPSHOT points at a snapshot directory
the job uses it and never opens a database connection. Otherwise it reads Neon with
scoped queries, subject to the egress guard's budget.
"""
from __future__ import annotations
import os

from asymx import snapshot as SN

DB_COLUMNS = ", ".join(SN.FACT_COLUMNS)


class SnapshotSource:
    kind = "snapshot"

    def __init__(self, path):
        self.snap = SN.Snapshot(path)

    def describe(self):
        m = self.snap.meta
        return (f"facts source: SNAPSHOT {m['snapshot_id']} cutoff {m['cutoff']} created {m['created_at']} "
                f"(scope: {m['complete_scope']}; {m['total_rows']:,} rows, "
                f"{len(self.snap.companies)} companies; normal selection uses the core phase only) "
                f"- no database access")

    def companies(self):
        return [dict(c) for c in self.snap.companies]

    def rows(self, cik, asof=None, tags=None):
        return self.snap.rows(cik, asof, tags)

    def all_rows(self, asof=None, tags=None):
        out = {}
        for c in self.snap.companies:
            out[c["cik"]] = self.snap.rows(c["cik"], asof, tags)
        return out


def print_header(src, env=None):
    """Tie every report to its transport: source kind, snapshot run id and checksum, and the
    export's own egress estimate. This job's own estimate prints at exit (egress_guard)."""
    e = os.environ if env is None else env
    print(src.describe())
    if src.kind == "snapshot":
        m = src.snap.meta
        print(f"snapshot_run_id: {e.get('SNAPSHOT_RUN_ID') or 'not recorded'} | "
              f"manifest sha256: {m['manifest_sha256'][:16]}... | "
              f"export egress estimate: {((m.get('egress_estimate_bytes') or 0) / 1e6):.1f} MB")
    else:
        print("snapshot_run_id: none (live scoped reads; this job's egress estimate prints at exit)")


class DbSource:
    kind = "database"

    def __init__(self, dsn):
        self.dsn = dsn

    def describe(self):
        return "facts source: NEON (scoped queries, egress-metered)"

    def companies(self):
        from asymx import store
        with store.conn(self.dsn) as c:
            c.execute("SET TRANSACTION READ ONLY")
            return [dict(r) for r in c.execute(
                "SELECT " + ", ".join(SN.COMPANY_COLUMNS) +
                " FROM companies WHERE active ORDER BY ticker").fetchall()]

    def rows(self, cik, asof=None, tags=None):
        from asymx import store
        sql = ("SELECT " + DB_COLUMNS + " FROM facts_raw WHERE cik = %s AND filed_at IS NOT NULL"
               " AND COALESCE(dimension_key,'')='' AND COALESCE(quarantined,FALSE)=FALSE")
        args = [cik]
        if asof is not None:
            sql += " AND filed_at <= %s"
            args.append(asof)
        if tags is not None:
            sql += " AND tag = ANY(%s)"
            args.append(list(tags))
        with store.conn(self.dsn) as c:
            c.execute("SET TRANSACTION READ ONLY")
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def all_rows(self, asof=None, tags=None):
        """Bulk read, scoped to ACTIVE companies only."""
        from asymx import store
        sql = ("SELECT " + DB_COLUMNS + " FROM facts_raw WHERE cik IN"
               " (SELECT cik FROM companies WHERE active) AND filed_at IS NOT NULL"
               " AND COALESCE(dimension_key,'')='' AND COALESCE(quarantined,FALSE)=FALSE")
        args = []
        if asof is not None:
            sql += " AND filed_at <= %s"
            args.append(asof)
        if tags is not None:
            sql += " AND tag = ANY(%s)"
            args.append(list(tags))
        out = {}
        with store.conn(self.dsn) as c:
            c.execute("SET TRANSACTION READ ONLY")
            for r in c.execute(sql, args):
                out.setdefault(r["cik"], []).append(dict(r))
        return out


class FactsSourceConfigError(RuntimeError):
    """Raised before any connect attempt when no usable source is configured."""


def open_source(env=None, dsn=None):
    e = os.environ if env is None else env
    path = str(e.get("FACTS_SNAPSHOT", "")).strip()
    if path:
        return SnapshotSource(path)
    from asymx import egress_guard
    if egress_guard.is_paused(e):
        raise FactsSourceConfigError(
            "NEON_PAUSED is set and FACTS_SNAPSHOT is not: there is no source to read. "
            "Point FACTS_SNAPSHOT at an export_snapshot folder (set snapshot_run_id on the "
            "workflow). Do not unset NEON_PAUSED without the client's instruction.")
    if dsn is None:
        from asymx.config import S
        dsn = S.neon_dsn
    return DbSource(dsn)
