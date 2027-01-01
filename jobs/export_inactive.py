"""Export inactive-CIK facts (client R4 migration ASYM-R4-MIGRATION-2027-01).
Chunked jsonl.gz same columns as Layer A snapshot. Budget 29.4 MB."""
import os, sys, gzip, json, hashlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.snapshot import FACT_COLUMNS, _enc

os.makedirs("inactive_snapshot/chunks", exist_ok=True)
last, total, n = 0, 0, 0
manifest = []
with store.conn(S.neon_dsn) as c:
    c.execute("SET TRANSACTION READ ONLY")
    while True:
        rows = c.execute(
            f"SELECT {','.join('f.'+c for c in FACT_COLUMNS)} FROM facts_raw f "
            "LEFT JOIN companies co ON co.cik=f.cik "
            "WHERE (co.cik IS NULL OR NOT co.active) AND f.raw_fact_id > %s "
            "ORDER BY f.raw_fact_id LIMIT 10000", (last,)).fetchall()
        if not rows:
            break
        n += 1
        path = f"inactive_snapshot/chunks/inactive-{n:06d}.jsonl.gz"
        with gzip.open(path, "wt") as fh:
            for r in rows:
                fh.write(json.dumps([_enc(col, r[col]) for col in FACT_COLUMNS]) + "\n")
        sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
        manifest.append({"file": path, "rows": len(rows), "sha256": sha})
        total += len(rows)
        last = rows[-1]["raw_fact_id"]
print("INACTIVE EXPORT REPORT")
print(f"rows: {total} chunks: {n}")
json.dump({"total_rows": total, "chunks": manifest},
          open("inactive_snapshot/meta.json", "w"), indent=1)
