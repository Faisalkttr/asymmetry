"""Archive old facts_raw rows to object storage: export -> verify -> delete (3 separate steps).

  MODE=export  ARCHIVE_BEFORE_YEAR=2017   writes one gzip JSONL per period_end year + manifest
  MODE=verify  ARCHIVE_BEFORE_YEAR=2017   re-downloads, checks SHA-256 and compares EVERY row
                                          with the live database; writes verified.json
  MODE=delete  ARCHIVE_BEFORE_YEAR=2017 ARCHIVE_CONFIRM=DELETE-2017-<manifest8>
                                          deletes ONLY the archived raw_fact_ids, then VACUUM

Nothing is deleted unless the manifest is verified and the confirmation text matches the
manifest. Rows are never modified. Needs OBJ_ENDPOINT/OBJ_ACCESS_KEY/OBJ_SECRET_KEY/OBJ_BUCKET.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date, datetime, timezone
import psycopg
from psycopg.rows import tuple_row
from asymx.config import S
from asymx import store, archive, egress_guard, archive_facts as A

BATCH = 5000


def _by(year_rows):
    return {r["raw_fact_id"]: A.canon(r) for r in year_rows}


def export(obj, before):
    cut = date(before, 1, 1)
    chunks, total = [], 0
    with store.conn(S.neon_dsn) as c:
        years = [r["y"] for r in c.execute(
            "SELECT DISTINCT EXTRACT(year FROM period_end)::int y FROM facts_raw "
            "WHERE period_end < %s ORDER BY 1", (cut,)).fetchall()]
        for y in years:
            rows = c.execute("""SELECT * FROM facts_raw WHERE period_end >= %s AND period_end < %s
                                ORDER BY raw_fact_id""", (date(y, 1, 1), date(y + 1, 1, 1))).fetchall()
            body, sha, n = A.encode_chunk(rows)
            key = A.chunk_key(before, y)
            if obj.exists(key):
                if A.sha256(obj.get(key)) != sha:
                    raise SystemExit(f"{key} already exists with different content — refusing to overwrite")
            else:                              # never re-put an identical object (a bucket lock would refuse)
                obj.put(key, body, "application/gzip")
            chunks.append(dict(year=y, key=key, rows=n, bytes=len(body), sha256=sha,
                               min_id=rows[0]["raw_fact_id"], max_id=rows[-1]["raw_fact_id"]))
            total += n
            print(f"exported {y}: {n:,} rows -> {len(body)/1048576:.1f} MiB")
        nonnull = c.execute("SELECT COUNT(*) n FROM facts_raw WHERE period_end IS NULL").fetchone()["n"]
    man = dict(table="facts_raw", before_year=before, total_rows=total, chunks=chunks,
               created_at=datetime.now(timezone.utc).isoformat(), rows_with_null_period_end_not_archived=nonnull)
    if obj.exists(A.manifest_key(before)):
        print("manifest already exists — left untouched (delete the cut-year folder to re-export)")
    else:
        obj.put(A.manifest_key(before), json.dumps(man, indent=1).encode(), "application/json")
    print(f"manifest written · {total:,} rows · {sum(x['bytes'] for x in chunks)/1048576:.1f} MiB compressed")


def _manifest(obj, before):
    raw = obj.get(A.manifest_key(before))
    return json.loads(raw), A.sha256(raw)


def verify(obj, before, allow_missing=False):
    man, msha = _manifest(obj, before)
    matched = 0
    with store.conn(S.neon_dsn) as c:
        for ch in man["chunks"]:
            body = obj.get(ch["key"])
            if A.sha256(body) != ch["sha256"]:
                raise SystemExit(f"{ch['key']}: SHA-256 mismatch — archive is corrupt")
            lines = A.decode_chunk(body)
            if len(lines) != ch["rows"]:
                raise SystemExit(f"{ch['key']}: {len(lines)} lines != manifest {ch['rows']}")
            ids = [json.loads(ln)["raw_fact_id"] for ln in lines]
            db = {}
            for i in range(0, len(ids), BATCH):
                rows = c.execute("SELECT * FROM facts_raw WHERE raw_fact_id = ANY(%s)", (ids[i:i+BATCH],)).fetchall()
                db.update(_by(rows))
            ok, m, miss, bad = A.compare_lines(lines, db, allow_missing)
            matched += m
            print(f"verify {ch['year']}: {m:,} identical · {miss:,} missing · {bad:,} different")
            if not ok:
                raise SystemExit("verification FAILED — nothing may be deleted")
    obj.put(A.verified_key(before), json.dumps(dict(manifest_sha256=msha, rows_compared=matched,
            verified_at=datetime.now(timezone.utc).isoformat())).encode(), "application/json")
    print(f"VERIFIED: {matched:,} rows identical to the archive · manifest {msha[:8]}")
    print(f"to delete, run MODE=delete with ARCHIVE_CONFIRM={A.confirm_token(before, msha)}")


def delete(obj, before, confirm):
    man, msha = _manifest(obj, before)
    if confirm != A.confirm_token(before, msha):
        raise SystemExit(f"confirmation text must be exactly {A.confirm_token(before, msha)}")
    if not obj.exists(A.verified_key(before)) or \
            json.loads(obj.get(A.verified_key(before)))["manifest_sha256"] != msha:
        raise SystemExit("no matching verified.json — run MODE=verify first")
    verify(obj, before, allow_missing=True)   # re-verify now; rows already gone are fine, any difference is not
    deleted = 0
    with store.conn(S.neon_dsn) as c:
        for ch in man["chunks"]:
            lines = A.decode_chunk(obj.get(ch["key"]))
            ids = [json.loads(ln)["raw_fact_id"] for ln in lines]
            for i in range(0, len(ids), BATCH):
                cur = c.execute("DELETE FROM facts_raw WHERE raw_fact_id = ANY(%s)", (ids[i:i+BATCH],))
                deleted += cur.rowcount
                c.commit()
            print(f"deleted {ch['year']}: {len(ids):,} ids")
    obj.put(A.deleted_key(before), json.dumps(dict(manifest_sha256=msha, rows_deleted=deleted,
            deleted_at=datetime.now(timezone.utc).isoformat())).encode(), "application/json")
    with egress_guard.connect(S.neon_dsn, row_factory=tuple_row, autocommit=True) as c:      # plain VACUUM: no extra space
        c.execute("VACUUM (ANALYZE) facts_raw")
    print(f"deleted {deleted:,} rows (expected {man['total_rows']:,}) · VACUUM done")
    if deleted != man["total_rows"]:
        raise SystemExit("deleted count differs from manifest — investigate before any further step")


def _clean(name, text):
    """Accept '2017' or 'before_year=2017' (people paste the label by mistake)."""
    t = (text or "").strip()
    return t.split("=", 1)[1].strip() if t.lower().startswith(name.lower() + "=") else t


def main():
    mode = _clean("mode", os.environ.get("MODE")).lower()
    yr = _clean("before_year", os.environ.get("ARCHIVE_BEFORE_YEAR"))
    if not yr.isdigit():
        raise SystemExit(f"before_year must be a 4-digit year such as 2017, got {yr!r}")
    before = int(yr)
    if mode not in ("export", "verify", "delete") or not (2005 <= before <= 2023):
        raise SystemExit("set mode=export|verify|delete and before_year (2005-2023)")
    if not archive.enabled():
        raise SystemExit("object storage secrets (OBJ_*) are not configured")
    obj = archive.S3Store()
    if mode == "export": export(obj, before)
    elif mode == "verify": verify(obj, before)
    else: delete(obj, before, _clean("confirm", os.environ.get("ARCHIVE_CONFIRM")))


if __name__ == "__main__":
    main()
