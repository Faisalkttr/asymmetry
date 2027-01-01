"""Export facts metadata + full companies from original DB (R4 shadow)."""
import os, sys, gzip, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

os.makedirs("metadata_export", exist_ok=True)
with store.conn(S.neon_dsn) as c:
    c.execute("SET TRANSACTION READ ONLY")
    with gzip.open("metadata_export/facts_metadata.jsonl.gz", "wt") as fh:
        last, n = 0, 0
        while True:
            rows = c.execute("""SELECT raw_fact_id,source_kind,frame,source_url,
              source_context_hash,ingested_at::text,run_id FROM facts_raw
              WHERE raw_fact_id>%s ORDER BY raw_fact_id LIMIT 20000""", (last,)).fetchall()
            if not rows: break
            for r in rows:
                fh.write(json.dumps(list(r.values())) + "\n"); n += 1
            last = rows[-1]["raw_fact_id"]
    comps = c.execute("""SELECT cik,ticker,name,sic,exchange,reporting_continuity,
      security_class,active FROM companies ORDER BY cik""").fetchall()
    with gzip.open("metadata_export/companies_full.jsonl.gz", "wt") as fh:
        for r in comps:
            fh.write(json.dumps(list(r.values())) + "\n")
print("METADATA EXPORT REPORT")
print(f"metadata rows: {n} companies: {len(comps)}")
