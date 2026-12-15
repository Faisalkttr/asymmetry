"""Pure helpers for archiving old facts_raw rows to object storage (no DB, no network).

Format: one gzip'd JSON-lines file per period_end year. Each line is the canonical JSON of
one facts_raw row (sorted keys, Decimals/dates as strings), so an archived line can be
compared byte-for-byte with the same row re-read from the database.
Gzip is written with mtime=0, so the same rows always give the same SHA-256.
"""
import gzip, hashlib, io, json
from datetime import date, datetime
from decimal import Decimal


def canon(row):
    def f(v):
        if isinstance(v, Decimal): return str(v)
        if isinstance(v, (date, datetime)): return v.isoformat()
        return v
    return json.dumps({k: f(v) for k, v in dict(row).items()}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False)


def encode_chunk(rows):
    """rows -> (gz_bytes, sha256_hex, n_rows). Rows must already be ordered by raw_fact_id."""
    raw = io.BytesIO()
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=9) as g:
        n = 0
        for r in rows:
            g.write(canon(r).encode("utf-8")); g.write(b"\n"); n += 1
    b = raw.getvalue()
    return b, hashlib.sha256(b).hexdigest(), n


def decode_chunk(b):
    return [ln for ln in gzip.decompress(b).decode("utf-8").split("\n") if ln]


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def chunk_key(before_year, year):
    return f"archive/facts_raw/before-{before_year}/period-{year}.jsonl.gz"


def manifest_key(before_year):
    return f"archive/facts_raw/before-{before_year}/manifest.json"


def verified_key(before_year):
    return f"archive-status/facts_raw/before-{before_year}/verified.json"


def deleted_key(before_year):
    return f"archive-status/facts_raw/before-{before_year}/deleted.json"


def confirm_token(before_year, manifest_sha):
    """The exact text a person must type to authorise deletion of the archived rows."""
    return f"DELETE-{before_year}-{manifest_sha[:8]}"


def compare_lines(archived, db_by_id, allow_missing=False):
    """archived: canonical lines; db_by_id: {raw_fact_id: canonical line}.
    Returns (matched, missing, mismatched). Missing is an error unless allow_missing."""
    matched = missing = mismatched = 0
    for ln in archived:
        rid = json.loads(ln)["raw_fact_id"]
        cur = db_by_id.get(rid)
        if cur is None:
            missing += 1
        elif cur == ln:
            matched += 1
        else:
            mismatched += 1
    ok = mismatched == 0 and (missing == 0 or allow_missing)
    return ok, matched, missing, mismatched
