"""Facts snapshot (Layer A): a chunked, resumable, checksummed export of Neon.

Client rules (19 Dec 2026): D9 expanded scope (undimensioned, dimensioned and quarantined rows,
undimensioned analytical facts first), D11 deterministic keyset-paginated chunks with a SHA-256 per
chunk, resume after the last verified fact id, never re-download a completed chunk unless its
integrity fails, a cutoff and scope frozen BEFORE the first chunk, and one final manifest.

Exporting quarantined or dimensioned rows does NOT make them eligible for calculations: the reader
returns only the `core` phase (undimensioned, non-quarantined) from rows(). Other phases are reachable
only through forensic_rows(). Dimensioned components are never summed here.

Layout of the export directory:
    plan.json                 frozen before the first chunk (cutoff, scope, columns, chunk size)
    companies.jsonl.gz        active companies (reporting-continuity metadata)
    chunks/<phase>-NNNNNN.jsonl.gz
    progress.json             verified chunks so far (what a resume reads)
    meta.json                 the final immutable manifest (written only when complete)
"""
from __future__ import annotations
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from decimal import Decimal

FORMAT = "asymx-facts-snapshot/3"      # /3: chunked layout, `quarantined` column, phases
REJECTED_FORMATS = ("asymx-facts-snapshot/1", "asymx-facts-snapshot/2")
RESUMABLE = True
FACT_COLUMNS = ("raw_fact_id", "cik", "taxonomy", "tag", "unit", "value", "decimals", "period_start",
                "period_end", "fy", "fp", "form", "accession", "filed_at", "dimension_key",
                "quarantined")
COMPANY_COLUMNS = ("cik", "ticker", "name", "sic", "exchange", "reporting_continuity",
                   "security_class")
_DATES = {"period_start", "period_end", "filed_at"}

# Phase order IS the priority order (client D9): analytical facts first, enrichment deferred.
PHASE_ORDER = ("core", "dimensioned", "quarantined")
PHASE_SQL = {
    "core": "COALESCE(dimension_key,'') = '' AND COALESCE(quarantined, FALSE) = FALSE",
    "dimensioned": "COALESCE(dimension_key,'') <> '' AND COALESCE(quarantined, FALSE) = FALSE",
    "quarantined": "COALESCE(quarantined, FALSE) = TRUE",
}
DEFAULT_CHUNK_ROWS = 10_000          # client: 10,000 to 25,000, subject to measured transfer size
MAX_ID = 2 ** 62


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




class SnapshotError(RuntimeError):
    pass


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)                          # atomic: a crash never leaves half a file


def _read_json(path):
    with open(path) as f:
        return json.load(f)


CHUNK_SQL = """
SELECT {cols}
FROM facts_raw
WHERE cik = ANY(%s)
  AND filed_at IS NOT NULL AND filed_at <= %s
  AND {phase}
  AND raw_fact_id > %s AND raw_fact_id <= %s
ORDER BY raw_fact_id
LIMIT %s
"""


def _chunk_name(phase, n):
    return os.path.join("chunks", f"{phase}-{n:06d}.jsonl.gz")


def _fetch(conn, ciks, cutoff, phase, lo, hi, limit):
    sql = CHUNK_SQL.format(cols=", ".join(FACT_COLUMNS), phase=PHASE_SQL[phase])
    return conn.execute(sql, (ciks, cutoff, lo, hi, limit)).fetchall()


def _write_chunk(out_dir, phase, n, rows):
    """Deterministic gzip of one chunk; returns the chunk record."""
    lines = [json.dumps([_enc(c, r[c]) for c in FACT_COLUMNS], separators=(",", ":")) for r in rows]
    rel = _chunk_name(phase, n)
    path = os.path.join(out_dir, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _gz_write(path + ".part", lines)
    os.replace(path + ".part", path)
    return dict(phase=phase, n=n, file=rel, rows=len(rows),
                first_id=int(rows[0]["raw_fact_id"]), last_id=int(rows[-1]["raw_fact_id"]),
                bytes=sum(len(x) + 1 for x in lines), file_bytes=os.path.getsize(path),
                sha256=_sha_file(path))


QUARANTINE_REASON_POLICY = (
    "The database stores no quarantine reason, only a boolean. Reasons shown by the reader are an "
    "INFERENCE from the one repository rule that sets the flag (basis DERIVED_FROM_RULE, "
    "is_recorded_fact false) and can be wrong for a row quarantined for some other reason that also "
    "matches the rule. Rows outside the rule report REASON_NOT_RECORDED. An externally supplied "
    "record (basis EXTERNAL_RECORD) overrides the inference for that row; the two are never merged.")


def _plan(out_dir, cutoff, phases, chunk_rows, snapshot_id):
    """Freeze cutoff and scope BEFORE the first chunk. On resume the plan must be identical."""
    p = os.path.join(out_dir, "plan.json")
    want = dict(format=FORMAT, snapshot_id=snapshot_id, cutoff=str(cutoff), phases=list(phases),
                chunk_rows=chunk_rows, fact_columns=list(FACT_COLUMNS),
                scope="active companies; filed_at <= cutoff; phases in priority order")
    if os.path.exists(p):
        have = _read_json(p)
        keys = ("format", "cutoff", "phases", "chunk_rows", "fact_columns")
        if any(have.get(k) != want[k] for k in keys):
            raise SnapshotError("plan.json differs from the requested cutoff/scope/chunk size: a "
                                "resume must use the frozen plan (start a new export directory)")
        return have
    _write_json(p, want)
    return want


def export(conn, out_dir, cutoff=None, phases=PHASE_ORDER, chunk_rows=DEFAULT_CHUNK_ROWS,
           meter=None, extra=None, scoped_count=None, snapshot_id=None):
    """Chunked, resumable, read-only export. Re-running with the same out_dir resumes.

    A stop (egress budget, crash) leaves every completed chunk verified on disk; the next run
    resumes after the last confirmed fact id and never refetches a chunk whose checksum holds.
    Returns the final manifest, or raises (EgressBudgetExceeded etc.) with progress preserved.
    """
    cutoff = cutoff or dt.date.today()
    phases = tuple(p for p in PHASE_ORDER if p in set(phases))
    if not phases:
        raise SnapshotError("no phases requested")
    os.makedirs(os.path.join(out_dir, "chunks"), exist_ok=True)
    snapshot_id = snapshot_id or f"snap-{cutoff}-{dt.datetime.now(dt.timezone.utc):%H%M%S}"
    plan = _plan(out_dir, cutoff, phases, chunk_rows, snapshot_id)
    conn.execute("SET TRANSACTION READ ONLY")

    cpath = os.path.join(out_dir, "companies.jsonl.gz")
    comps = conn.execute("SELECT " + ", ".join(COMPANY_COLUMNS)
                         + " FROM companies WHERE active ORDER BY ticker").fetchall()
    ciks = [c["cik"] for c in comps]
    if not os.path.exists(cpath):
        _gz_write(cpath + ".part", (json.dumps([c[k] for k in COMPANY_COLUMNS], separators=(",", ":"))
                                    for c in comps))
        os.replace(cpath + ".part", cpath)

    progress_path = os.path.join(out_dir, "progress.json")
    prog = _read_json(progress_path) if os.path.exists(progress_path) else dict(chunks=[], phase_done={})

    # 1. verify completed chunks; refetch ONLY a failed chunk, by its exact id range
    prev_last = {}
    for rec in prog["chunks"]:
        path = os.path.join(out_dir, rec["file"])
        ok = os.path.exists(path) and _sha_file(path) == rec["sha256"]
        if not ok:
            lo = prev_last.get(rec["phase"], 0)
            rows = _fetch(conn, ciks, plan["cutoff"], rec["phase"], lo, rec["last_id"], rec["rows"] + 1)
            fresh = _write_chunk(out_dir, rec["phase"], rec["n"], rows) if rows else None
            if not fresh or fresh["sha256"] != rec["sha256"] or fresh["rows"] != rec["rows"]:
                raise SnapshotError(f"{rec['file']}: integrity failure and the refetched range does not "
                                    f"reproduce it; source data changed after the frozen cutoff")
        prev_last[rec["phase"]] = rec["last_id"]

    # 2. continue each phase, in priority order, after its last confirmed fact id
    for phase in phases:
        if prog["phase_done"].get(phase):
            continue
        done = [r for r in prog["chunks"] if r["phase"] == phase]
        lo = done[-1]["last_id"] if done else 0
        n = len(done)
        while True:
            before = meter.bytes if meter else 0
            rows = _fetch(conn, ciks, plan["cutoff"], phase, lo, MAX_ID, chunk_rows)
            if rows:
                n += 1
                rec = _write_chunk(out_dir, phase, n, rows)
                rec["wire_bytes_estimate"] = (meter.bytes - before) if meter else None
                rec["cutoff"] = plan["cutoff"]              # frozen; identical on every chunk
                rec["snapshot_id"] = plan["snapshot_id"]
                prog["chunks"].append(rec)
                lo = rec["last_id"]
                _write_json(progress_path, prog)          # progress is durable after every chunk
            if len(rows) < chunk_rows:
                prog["phase_done"][phase] = True
                _write_json(progress_path, prog)
                break

    return _finalise(out_dir, plan, prog, comps, meter, extra, scoped_count)


def _finalise(out_dir, plan, prog, comps, meter, extra, scoped_count):
    phases = plan["phases"]
    per_phase = {p: sum(r["rows"] for r in prog["chunks"] if r["phase"] == p) for p in PHASE_ORDER}
    total = sum(per_phase[p] for p in phases)
    tags, dims = set(), 0
    dim_by_phase = {p: [0, 0] for p in PHASE_ORDER}          # [rows with a dimension, rows without]
    ti, di = FACT_COLUMNS.index("tag"), FACT_COLUMNS.index("dimension_key")
    for rec in prog["chunks"]:
        with gzip.open(os.path.join(out_dir, rec["file"]), "rt") as f:
            for line in f:
                row = json.loads(line)
                tags.add(row[ti])
                has_dim = bool(row[di])
                dim_by_phase[rec["phase"]][0 if has_dim else 1] += 1
                if has_dim:
                    dims += 1
    # Coverage verification (client D11 steps 6 to 7): runs on EVERY finalisation, so a resumed
    # export is checked exactly like an uninterrupted one. Row counts alone would let a lost tag
    # family or a mis-phased dimensioned row through.
    if dim_by_phase["core"][0]:
        raise SnapshotError(f"{dim_by_phase['core'][0]:,} dimensioned rows landed in the core phase: "
                            f"normal selection would see them; the export is NOT accepted")
    if dim_by_phase["dimensioned"][1]:
        raise SnapshotError(f"{dim_by_phase['dimensioned'][1]:,} undimensioned rows landed in the "
                            f"dimensioned phase; the export is NOT accepted")
    tag_cov = None
    if scoped_count is not None and scoped_count.get("distinct_tags") is not None:
        want_tags = int(scoped_count["distinct_tags"])
        full = tuple(phases) == PHASE_ORDER
        ok_tags = (len(tags) == want_tags) if full else (len(tags) <= want_tags)
        tag_cov = dict(scoped_distinct_tags=want_tags, exported_distinct_tags=len(tags),
                       phases_complete=full, matches=ok_tags)
        if not ok_tags:
            raise SnapshotError(f"tag coverage: exported {len(tags):,} distinct tags, scoped count "
                                f"reports {want_tags:,}: a tag family is missing or extra; the "
                                f"export is NOT accepted")
    chunk_list = [{k: v for k, v in r.items() if k != "wire_bytes_estimate"} for r in prog["chunks"]]
    manifest_sha = hashlib.sha256(json.dumps(chunk_list, sort_keys=True,
                                             separators=(",", ":")).encode()).hexdigest()
    recon = None
    if scoped_count is not None:
        want = sum(int(scoped_count[k]) for k in
                   ({"core": "undimensioned_rows", "dimensioned": "dimensioned_rows",
                     "quarantined": "quarantined_rows"}[p] for p in phases))
        recon = dict(scoped_count_rows=want, exported_rows=total, matches=(want == total))
        if want != total:
            raise SnapshotError(f"row count {total:,} does not match the scoped count {want:,} for "
                                f"phases {phases}: the export is NOT accepted")
    complete = "full" if tuple(phases) == PHASE_ORDER else "partial: " + ", ".join(phases)
    meta = dict(format=FORMAT, snapshot_id=plan["snapshot_id"], cutoff=plan["cutoff"],
                created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                phases=phases, complete_scope=complete, chunk_rows=plan["chunk_rows"],
                fact_columns=list(FACT_COLUMNS), company_columns=list(COMPANY_COLUMNS),
                companies=dict(rows=len(comps), sha256=_sha_file(os.path.join(out_dir, "companies.jsonl.gz"))),
                chunks=chunk_list, chunk_count=len(chunk_list), manifest_sha256=manifest_sha,
                rows_by_phase={p: per_phase[p] for p in phases}, total_rows=total,
                distinct_tags=len(tags), dimensioned_rows_in_export=dims,
                wire_bytes_estimate=sum((r.get("wire_bytes_estimate") or 0) for r in prog["chunks"]),
                egress_estimate_bytes=(meter.bytes if meter else None), reconciliation=recon,
                quarantine_reason_policy=QUARANTINE_REASON_POLICY, tag_coverage=tag_cov, dimension_rows_by_phase={p: dim_by_phase[p][0] for p in phases},
                **(extra or {}))
    _write_json(os.path.join(out_dir, "meta.json"), meta)
    return meta


class Snapshot:
    """Read side. rows() serves ONLY the core phase: quarantined and dimensioned observations are
    never eligible for normal factor selection (client D9). forensic_rows() is explicit."""

    def __init__(self, path, external_reasons=None):
        """external_reasons: optional {raw_fact_id: reason} supplied from an external record of why
        a row was quarantined. It OVERRIDES the rule-derived inference for that row (never merged)."""
        self.path = path
        self.external_reasons = {int(k): str(v) for k, v in (external_reasons or {}).items()}
        mp = os.path.join(path, "meta.json")
        if not os.path.exists(mp):
            raise SnapshotError("no meta.json: the export is incomplete (resume it before use)")
        self.meta = _read_json(mp)
        fmt = self.meta.get("format")
        if fmt in REJECTED_FORMATS:
            raise SnapshotError(f"{fmt} is no longer accepted (chunked /3 layout with quarantine "
                                f"flags is required); re-export as {FORMAT}")
        if fmt != FORMAT:
            raise SnapshotError(f"unknown snapshot format {fmt!r}")
        if tuple(self.meta["fact_columns"]) != FACT_COLUMNS:
            raise SnapshotError("snapshot columns differ from this code version")
        self.companies = self._read_companies()
        self._core, self._other = {}, {}
        self._read_chunks()

    def _read_companies(self):
        p = os.path.join(self.path, "companies.jsonl.gz")
        if _sha_file(p) != self.meta["companies"]["sha256"]:
            raise SnapshotError("companies.jsonl.gz: checksum mismatch")
        out = []
        with gzip.open(p, "rt") as f:
            for line in f:
                out.append(dict(zip(COMPANY_COLUMNS, json.loads(line))))
        if len(out) != self.meta["companies"]["rows"]:
            raise SnapshotError("companies: row count mismatch")
        return out

    def _read_chunks(self):
        chunks = self.meta["chunks"]
        calc = hashlib.sha256(json.dumps(chunks, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if calc != self.meta["manifest_sha256"]:
            raise SnapshotError("manifest checksum mismatch")
        total = 0
        ci = FACT_COLUMNS.index("cik")
        for rec in chunks:
            p = os.path.join(self.path, rec["file"])
            if not os.path.exists(p) or _sha_file(p) != rec["sha256"]:
                raise SnapshotError(f"{rec['file']}: checksum mismatch or missing")
            n = 0
            with gzip.open(p, "rt") as f:
                for line in f:
                    row = json.loads(line)
                    if rec["phase"] == "core":
                        self._core.setdefault(row[ci], []).append(row)
                    else:
                        self._other.setdefault((rec["phase"], row[ci]), []).append(row)
                    n += 1
            if n != rec["rows"]:
                raise SnapshotError(f"{rec['file']}: row count mismatch")
            total += n
        if total != self.meta["total_rows"]:
            raise SnapshotError("total row count mismatch")

    @staticmethod
    def _filter(rows, asof, tags):
        asof = dt.date.fromisoformat(str(asof)[:10]) if asof else None
        tagset = set(tags) if tags is not None else None
        out = []
        for row in rows:
            d = _dec_row(row)
            if asof is not None and d["filed_at"] > asof:
                continue
            if tagset is not None and d["tag"] not in tagset:
                continue
            out.append(d)
        return out

    def rows(self, cik, asof=None, tags=None):
        """Normal factor selection: core phase only (undimensioned, non-quarantined)."""
        return self._filter(self._core.get(cik, ()), asof, tags)

    def forensic_rows(self, cik, phase, asof=None, tags=None):
        """Dimensioned or quarantined observations, for investigation only. Never feed these to
        factor selection, and never add dimensioned components together."""
        if phase not in ("dimensioned", "quarantined"):
            raise SnapshotError("forensic_rows serves the 'dimensioned' or 'quarantined' phase")
        out = self._filter(self._other.get((phase, cik), ()), asof, tags)
        if phase == "quarantined":
            from asymx.quarantine_rules import derived_reason
            for d in out:
                ext = self.external_reasons.get(int(d["raw_fact_id"]))
                if ext is not None:                 # an external record beats any inference
                    d["quarantine_reason"], d["quarantine_reason_basis"] = ext, "EXTERNAL_RECORD"
                    d["quarantine_reason_is_recorded_fact"] = True
                else:                               # inference from the rule; never a recorded fact
                    d["quarantine_reason"], d["quarantine_reason_basis"] = derived_reason(
                        d["tag"], d["period_start"])
                    d["quarantine_reason_is_recorded_fact"] = (
                        None if d["quarantine_reason_basis"] == "NOT_RECORDED" else False)
        return out

    def row_count(self):
        return self.meta["rows_by_phase"].get("core", 0)
