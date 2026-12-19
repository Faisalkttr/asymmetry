"""Raw fact identity, explicit duplicate policy, and source-to-storage reconciliation.

Identity excludes VALUE. Two observations sharing full source context but differing in
value are a CONTRADICTION: both are stored and the conflict is recorded. Nothing is
silently overwritten.
"""
import hashlib, json
from decimal import Decimal
from asymx import store

IDENTITY_FIELDS = ("source_kind", "cik", "accession", "taxonomy", "tag", "unit",
                   "period_start", "period_end", "fy", "fp", "form", "frame",
                   "dimension_key")


def _norm(v):
    return "" if v is None else str(v)


def context_hash(obs):
    payload = {k: _norm(obs.get(k)) for k in IDENTITY_FIELDS}
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _dec(v):
    return Decimal(str(v))


def scope_payload(payload, tags):
    """Keep only `tags` and shrink source_count by the rows dropped on purpose, so the
    source-to-storage reconciliation still balances (source = inserted + dedup + skipped).
    Out-of-scope rows are not 'lost'; they were never requested."""
    keep = [r for r in payload["rows"] if r["tag"] in tags]
    dropped = len(payload["rows"]) - len(keep)
    return dict(payload, rows=keep, source_count=payload["source_count"] - dropped,
                out_of_scope=dropped)


def plan_inserts(rows, existing):
    """Pure, testable decision function.

    existing: {hash: set(Decimal values already stored)}
    Returns (to_insert, dedup_exact, conflicts, seen_counts).
    Handles duplicates WITHIN the batch as well as against the database.
    """
    seen = {h: set(vals) for h, vals in (existing or {}).items()}
    to_insert, conflicts = [], []
    dedup = 0
    for r in rows:
        h = context_hash(r)
        r["source_context_hash"] = h
        v = _dec(r["value"])
        prior = seen.get(h)
        if prior is None:
            seen[h] = {v}
            to_insert.append(r)
        elif v in prior:
            dedup += 1                      # exact duplicate -> idempotent skip
        else:
            conflicts.append(dict(source_context_hash=h, cik=r["cik"], tag=r["tag"],
                                  accession=r.get("accession"),
                                  existing_value=sorted(prior)[0], incoming_value=v,
                                  filed_at=r.get("filed_at")))
            prior.add(v)
            to_insert.append(r)             # contradiction preserved, not merged
    return to_insert, dedup, conflicts


def load_existing(dsn, cik):
    with store.conn(dsn) as c:
        rows = c.execute("""SELECT source_context_hash h, value v FROM facts_raw
                            WHERE cik=%s""", (cik,)).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["h"], set()).add(_dec(r["v"]))
    return out


def ingest_company(dsn, cik, ticker, payload, run_id):
    """payload = raw_fact_rows(...) output. Returns a reconciliation record."""
    existing = load_existing(dsn, cik)
    to_insert, dedup, conflicts = plan_inserts(payload["rows"], existing)
    with store.conn(dsn) as c:
        if to_insert:
            with c.cursor() as cur:
                cur.executemany("""
                    INSERT INTO facts_raw(cik,source_kind,accession,taxonomy,tag,unit,
                        period_start,period_end,fy,fp,form,frame,dimension_key,decimals,
                        value,filed_at,source_url,source_context_hash,run_id)
                    VALUES(%(cik)s,%(source_kind)s,%(accession)s,%(taxonomy)s,%(tag)s,
                        %(unit)s,%(period_start)s,%(period_end)s,%(fy)s,%(fp)s,%(form)s,
                        %(frame)s,%(dimension_key)s,%(decimals)s,%(value)s,%(filed_at)s,
                        %(source_url)s,%(source_context_hash)s,%(run_id)s)""",
                    [dict(r, run_id=run_id) for r in to_insert])
        if conflicts:
            with c.cursor() as cur:
                cur.executemany("""
                    INSERT INTO fact_conflicts(source_context_hash,cik,tag,accession,
                        existing_value,incoming_value,filed_at,run_id)
                    VALUES(%(source_context_hash)s,%(cik)s,%(tag)s,%(accession)s,
                        %(existing_value)s,%(incoming_value)s,%(filed_at)s,%(run_id)s)""",
                    [dict(x, run_id=run_id) for x in conflicts])
        rec = dict(run_id=run_id, cik=cik, ticker=ticker, source_kind="companyfacts",
                   source_count=payload["source_count"], inserted_count=len(to_insert),
                   dedup_exact_count=dedup, conflict_count=len(conflicts),
                   skipped_count=payload["skipped"])
        rec["reconciled"] = (rec["source_count"] ==
                             rec["inserted_count"] + rec["dedup_exact_count"] + rec["skipped_count"])
        rec["note"] = "" if rec["reconciled"] else "SOURCE/STORAGE MISMATCH"
        c.execute("""INSERT INTO fact_ingest_log(run_id,cik,ticker,source_kind,source_count,
                       inserted_count,dedup_exact_count,conflict_count,skipped_count,
                       reconciled,note)
                     VALUES(%(run_id)s,%(cik)s,%(ticker)s,%(source_kind)s,%(source_count)s,
                       %(inserted_count)s,%(dedup_exact_count)s,%(conflict_count)s,
                       %(skipped_count)s,%(reconciled)s,%(note)s)""", rec)
        c.commit()
    return rec
