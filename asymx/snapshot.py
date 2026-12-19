"""Facts snapshot: one budgeted read of Neon, then every read-only job works offline.

The snapshot holds, for ACTIVE companies only, the undimensioned, non-quarantined rows
of facts_raw (the engines ignore dimensioned facts) plus the active company list. It
is written as deterministic gzip JSON-lines with a meta.json carrying row counts and
SHA-256 checksums, so a consumer can prove it read exactly what was exported.

Point-in-time reads still work: rows keep filed_at, and a consumer filters by its own
as-of date in memory. Nothing is summarised, so no history is lost.
"""
from __future__ import annotations
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from decimal import Decimal

FORMAT = "asymx-facts-snapshot/2"      # /2 adds `decimals`; /1 snapshots are rejected
REJECTED_FORMATS = ("asymx-facts-snapshot/1",)
FACT_COLUMNS = ("raw_fact_id", "cik", "taxonomy", "tag", "unit", "value", "decimals", "period_start",
                "period_end", "fy", "fp", "form", "accession", "filed_at", "dimension_key")
COMPANY_COLUMNS = ("cik", "ticker", "name", "sic", "exchange", "reporting_continuity",
                   "security_class")
_DATES = {"period_start", "period_end", "filed_at"}


def _enc(col, v):
    if v is None:
        return None
    if col in _DATES:
        return v.isoformat() if hasattr(v, "isoformat") else str(v)[:10]
    if col == "value":
        return str(v)
    return v


def _dec_row(row):
    d = dict(zip(FACT_COLUMNS, row))
    for c in _DATES:
        if d[c] is not None:
            d[c] = dt.date.fromisoformat(d[c])
    if d["value"] is not None:
        d["value"] = Decimal(d["value"])
    return d


def _gz_write(path, lines):
    """Deterministic gzip (mtime 0) so the same data gives the same checksum."""
    h = hashlib.sha256()
    n = 0
    raw = open(path, "wb")
    try:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as gz:
            for line in lines:
                gz.write((line + "\n").encode())
                n += 1
    finally:
        raw.close()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return n, h.hexdigest()


FACTS_SQL = """
SELECT {cols}
FROM facts_raw
WHERE cik = ANY(%s)
  AND filed_at IS NOT NULL AND filed_at <= %s
  AND COALESCE(dimension_key, '') = ''
  AND COALESCE(quarantined, FALSE) = FALSE
ORDER BY cik, tag, unit, period_end, filed_at, accession, raw_fact_id
"""


def export(conn, out_dir, asof=None, meter=None, extra=None):
    """Read-only export. `conn` is an open connection (egress-metered via store.conn)."""
    asof = asof or dt.date.today()
    os.makedirs(out_dir, exist_ok=True)
    conn.execute("SET TRANSACTION READ ONLY")
    comps = conn.execute(
        "SELECT " + ", ".join(COMPANY_COLUMNS) + " FROM companies WHERE active ORDER BY ticker"
    ).fetchall()
    ciks = [c["cik"] for c in comps]

    n_c, sha_c = _gz_write(os.path.join(out_dir, "companies.jsonl.gz"),
                           (json.dumps([c[k] for k in COMPANY_COLUMNS], separators=(",", ":"))
                            for c in comps))

    def fact_lines():
        sql = FACTS_SQL.format(cols=", ".join(FACT_COLUMNS))
        with conn.cursor(name="snapshot_facts") as cur:
            cur.itersize = 5000
            cur.execute(sql, (ciks, asof))
            for r in cur:
                yield json.dumps([_enc(c, r[c]) for c in FACT_COLUMNS], separators=(",", ":"))

    n_f, sha_f = _gz_write(os.path.join(out_dir, "facts.jsonl.gz"), fact_lines())
    meta = dict(format=FORMAT, created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                asof=str(asof), fact_columns=list(FACT_COLUMNS),
                company_columns=list(COMPANY_COLUMNS),
                scope="active companies; undimensioned; non-quarantined; filed_at <= asof",
                companies=dict(rows=n_c, sha256=sha_c),
                facts=dict(rows=n_f, sha256=sha_f),
                egress_estimate_bytes=(meter.bytes if meter else None),
                **(extra or {}))
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
    return meta


class SnapshotError(RuntimeError):
    pass


class Snapshot:
    """Read side. Rows are held as tuples per company and turned into dicts on demand."""

    def __init__(self, path):
        self.path = path
        with open(os.path.join(path, "meta.json")) as f:
            self.meta = json.load(f)
        fmt = self.meta.get("format")
        if fmt in REJECTED_FORMATS:
            raise SnapshotError(f"{fmt} is no longer accepted (it lacks `decimals`, needed for "
                                f"presentation-scale checks); re-export as {FORMAT}")
        if fmt != FORMAT:
            raise SnapshotError(f"unknown snapshot format {fmt!r}")
        if tuple(self.meta["fact_columns"]) != FACT_COLUMNS:
            raise SnapshotError("snapshot columns differ from this code version")
        self.companies = self._read_companies()
        self._by_cik = self._read_facts()

    def _verified(self, name, key):
        p = os.path.join(self.path, name)
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != self.meta[key]["sha256"]:
            raise SnapshotError(f"{name}: checksum mismatch")
        return p

    def _read_companies(self):
        p = self._verified("companies.jsonl.gz", "companies")
        out = []
        with gzip.open(p, "rt") as f:
            for line in f:
                out.append(dict(zip(COMPANY_COLUMNS, json.loads(line))))
        if len(out) != self.meta["companies"]["rows"]:
            raise SnapshotError("companies: row count mismatch")
        return out

    def _read_facts(self):
        p = self._verified("facts.jsonl.gz", "facts")
        by, n = {}, 0
        with gzip.open(p, "rt") as f:
            for line in f:
                row = json.loads(line)
                by.setdefault(row[1], []).append(row)   # index 1 = cik
                n += 1
        if n != self.meta["facts"]["rows"]:
            raise SnapshotError("facts: row count mismatch")
        return by

    def rows(self, cik, asof=None, tags=None):
        asof = dt.date.fromisoformat(str(asof)[:10]) if asof else None
        tagset = set(tags) if tags is not None else None
        out = []
        for row in self._by_cik.get(cik, ()):
            d = _dec_row(row)
            if asof is not None and d["filed_at"] > asof:
                continue
            if tagset is not None and d["tag"] not in tagset:
                continue
            out.append(d)
        return out

    def row_count(self):
        return self.meta["facts"]["rows"]
