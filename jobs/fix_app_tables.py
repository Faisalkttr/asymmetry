import os
from asymx.egress_guard import connect
with connect(os.environ["NEON_DSN_COMPACT"]) as c:
    with c.cursor() as cur:
        cur.execute("DROP VIEW IF EXISTS filings")
        cur.execute("CREATE TABLE IF NOT EXISTS filings(accession TEXT PRIMARY KEY,cik TEXT,form TEXT,filed DATE,url TEXT)")
        cur.execute("INSERT INTO filings SELECT DISTINCT accession,cik::text,form,filed_at::date,source_url FROM facts_raw ON CONFLICT DO NOTHING")
        cur.execute("ALTER TABLE qualification_log ADD COLUMN IF NOT EXISTS id BIGSERIAL PRIMARY KEY, ADD COLUMN IF NOT EXISTS cik TEXT, ADD COLUMN IF NOT EXISTS as_of DATE, ADD COLUMN IF NOT EXISTS policy_version TEXT, ADD COLUMN IF NOT EXISTS retryable BOOLEAN, ADD COLUMN IF NOT EXISTS filters JSONB, ADD COLUMN IF NOT EXISTS warnings JSONB, ADD COLUMN IF NOT EXISTS data_quality_score REAL, ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ DEFAULT now()")
        cur.execute("SELECT count(*) FROM filings"); print("APP TABLES FIXED",cur.fetchone())
    c.commit()
