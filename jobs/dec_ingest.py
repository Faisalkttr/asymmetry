"""Bounded Dec 18-31 2026 ingestion (ASYM-R4-DEC-INGEST-2027-01).
Active 500, 56 tags, filed_at window, run_id recorded, stop if >6000 new facts."""
import os, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, facts_store
from asymx.ingest.sec import SEC, raw_fact_rows

RUN = "dec-ingest-2027-01-" + uuid.uuid4().hex[:8]
AFTER, CUTOFF = "2026-12-18", "2026-12-31"

def main():
    dsn = os.environ["NEON_DSN_COMPACT"]
    sec = SEC(S.sec_ua)
    with store.conn(dsn) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS fact_conflicts(id BIGSERIAL PRIMARY KEY,
          source_context_hash TEXT,cik TEXT,tag TEXT,accession TEXT,existing_value NUMERIC,
          incoming_value NUMERIC,filed_at DATE,resolution TEXT DEFAULT 'UNRESOLVED',
          run_id TEXT,created_at TIMESTAMPTZ DEFAULT now())""")
        c.execute("""CREATE TABLE IF NOT EXISTS fact_ingest_log(id BIGSERIAL PRIMARY KEY,
          run_id TEXT,cik TEXT,ticker TEXT,source_kind TEXT,source_count INT,
          inserted_count INT,dedup_exact_count INT,conflict_count INT,skipped_count INT,
          reconciled BOOLEAN,note TEXT,created_at TIMESTAMPTZ DEFAULT now())""")
        c.commit()
        active = c.execute("SELECT cik,ticker FROM companies WHERE active ORDER BY ticker").fetchall()
        before = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
    print("DEC INGEST REPORT", RUN, "before", before, "companies", len(active))
    inserted = dedup = conflicts = companies_hit = 0
    accessions = set()
    for r in active:
        cf = sec.companyfacts(r["cik"])
        payload = raw_fact_rows(r["cik"], cf)
        rows = [x for x in payload["rows"] if AFTER <= str(x["filed_at"]) <= CUTOFF]
        if not rows:
            continue
        companies_hit += 1
        accessions.update(x["accession"] for x in rows)
        sub = {"rows": rows, "source_count": len(rows), "skipped": 0}
        rec = facts_store.ingest_company(dsn, r["cik"], r["ticker"], sub, RUN)
        inserted += rec.get("inserted_count",0); dedup += rec.get("dedup_exact_count",0)
        conflicts += rec.get("conflict_count",0)
        print(r["ticker"], "rows", len(rows), rec)
        if inserted > 6000:
            print("STOP scope exceeded"); break
    with store.conn(dsn) as c:
        after = c.execute("SELECT COUNT(*) n FROM facts_raw").fetchone()["n"]
        size = c.execute("SELECT pg_database_size(current_database())/1e6 s").fetchone()["s"]
    print(f"inserted={inserted} dedup={dedup} conflicts={conflicts} companies_hit={companies_hit} accessions={len(accessions)}")
    print(f"after={after} delta={after-before} size_mb={float(size):.1f}")

if __name__ == "__main__":
    main()
