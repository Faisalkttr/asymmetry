-- ASYM-X schema — SINGLE OWNER OF STRUCTURE.
-- The Streamlit app and all jobs perform NO DDL. Apply with store.init_schema()
-- or manually in Neon. Every statement is idempotent (IF NOT EXISTS / OR REPLACE).

-- ---------- registry ----------
CREATE TABLE IF NOT EXISTS companies(
  cik TEXT PRIMARY KEY,
  ticker TEXT, name TEXT, sic TEXT, exchange TEXT,
  active BOOLEAN DEFAULT FALSE,
  reporting_continuity TEXT,
  operating_start_q TEXT,
  security_class TEXT,
  screen_status TEXT,
  screened_on DATE,
  next_review_at DATE);
CREATE INDEX IF NOT EXISTS companies_screen_queue
  ON companies(active, next_review_at, ticker);
CREATE INDEX IF NOT EXISTS companies_ticker ON companies(ticker);

-- ---------- legacy lossy facts (forensic; app read path until cutover) ----------
CREATE TABLE IF NOT EXISTS facts(
  id BIGSERIAL PRIMARY KEY,
  cik TEXT REFERENCES companies(cik),
  tag TEXT, val NUMERIC, unit TEXT,
  period_start DATE, period_end DATE, fy INT, fp TEXT, form TEXT,
  accession TEXT, filed DATE, source_url TEXT,
  retrieved_at TIMESTAMPTZ DEFAULT now(),
  kind TEXT CHECK (kind IN ('reported','estimated','ai_extracted')),
  confidence REAL, passage TEXT,
  UNIQUE (cik, tag, period_end, fp, accession));

-- ---------- raw facts: append-only, surrogate key, value EXCLUDED from identity ----------
CREATE TABLE IF NOT EXISTS facts_raw(
  raw_fact_id BIGSERIAL PRIMARY KEY,
  cik TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  accession TEXT, taxonomy TEXT, tag TEXT NOT NULL, unit TEXT,
  period_start DATE, period_end DATE, fy INT, fp TEXT, form TEXT, frame TEXT,
  dimension_key TEXT NOT NULL DEFAULT '',
  decimals INT, value NUMERIC, filed_at DATE, source_url TEXT,
  source_context_hash TEXT NOT NULL,
  ingested_at TIMESTAMPTZ DEFAULT now(),
  run_id TEXT);
CREATE INDEX IF NOT EXISTS fr_hash ON facts_raw(source_context_hash);
CREATE INDEX IF NOT EXISTS fr_econ ON facts_raw(cik, tag, unit, period_end);
CREATE INDEX IF NOT EXISTS fr_pit  ON facts_raw(cik, filed_at);

CREATE TABLE IF NOT EXISTS fact_conflicts(
  id BIGSERIAL PRIMARY KEY,
  source_context_hash TEXT, cik TEXT, tag TEXT, accession TEXT,
  existing_value NUMERIC, incoming_value NUMERIC, filed_at DATE,
  resolution TEXT DEFAULT 'UNRESOLVED', run_id TEXT,
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS fact_ingest_log(
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT, cik TEXT, ticker TEXT, source_kind TEXT,
  source_count INT, inserted_count INT, dedup_exact_count INT,
  conflict_count INT, skipped_count INT, reconciled BOOLEAN,
  note TEXT, created_at TIMESTAMPTZ DEFAULT now());

-- Normalized CURRENT-STATE selection layer. NOT point-in-time (see asymx/pit.py).
CREATE OR REPLACE VIEW facts_normalized AS
SELECT DISTINCT ON (
    cik, taxonomy, tag, unit,
    COALESCE(period_start, DATE '0001-01-01'), period_end, dimension_key)
  raw_fact_id, cik, taxonomy, tag, unit, period_start, period_end,
  fy, fp, form, frame, dimension_key, value, filed_at, accession, source_kind
FROM facts_raw
ORDER BY cik, taxonomy, tag, unit,
         COALESCE(period_start, DATE '0001-01-01'), period_end, dimension_key,
         filed_at DESC NULLS LAST, accession DESC NULLS LAST, raw_fact_id DESC;

-- ---------- derived quarterly series (written by daily) ----------
CREATE TABLE IF NOT EXISTS quarterly_revenue(
  cik TEXT NOT NULL, fiscal_year INT NOT NULL, fiscal_quarter TEXT NOT NULL,
  revenue NUMERIC, period_start DATE, period_end DATE,
  accession TEXT, filed DATE, source TEXT,
  updated_at TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (cik, fiscal_year, fiscal_quarter));

-- ---------- filings / prices / macro ----------
CREATE TABLE IF NOT EXISTS filings(
  accession TEXT PRIMARY KEY,
  cik TEXT, form TEXT, filed DATE, url TEXT);
CREATE INDEX IF NOT EXISTS filings_cik_filed ON filings(cik, filed);

CREATE TABLE IF NOT EXISTS prices(
  cik TEXT NOT NULL, trade_date DATE NOT NULL,
  close DOUBLE PRECISION, volume DOUBLE PRECISION,
  PRIMARY KEY (cik, trade_date));

CREATE TABLE IF NOT EXISTS macro(
  series TEXT NOT NULL, asof DATE NOT NULL, obs_date DATE NOT NULL,
  val NUMERIC,
  PRIMARY KEY (series, asof, obs_date));

-- ---------- qualification ----------
CREATE TABLE IF NOT EXISTS qualification_log(
  id BIGSERIAL PRIMARY KEY,
  cik TEXT, as_of DATE, policy_version TEXT,
  status TEXT, reason_code TEXT, stage TEXT, retryable BOOLEAN,
  filters JSONB, warnings JSONB, data_quality_score REAL,
  reviewed_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ql_asof ON qualification_log(as_of);
CREATE INDEX IF NOT EXISTS ql_cik_id ON qualification_log(cik, id DESC);

-- ---------- pipeline observability ----------
CREATE TABLE IF NOT EXISTS index_probe_log(
  id BIGSERIAL PRIMARY KEY,
  run_on DATE, attempted_date DATE, url TEXT,
  http_status INT, content_type TEXT, response_bytes INT, duration_ms INT,
  status_category TEXT, parsed_count INT, inserted_count INT,
  error_detail TEXT, created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ipl_run ON index_probe_log(run_on DESC);

CREATE TABLE IF NOT EXISTS pipeline_status(
  id INT PRIMARY KEY DEFAULT 1,
  last_success_at TIMESTAMPTZ,
  latest_index_date DATE, latest_filing_observed DATE, latest_filing_inserted DATE,
  index_status TEXT, universe INT, facts INT, filings INT, notes TEXT);

-- ---------- golden set ----------
CREATE TABLE IF NOT EXISTS golden_set(
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT, bucket TEXT, cik TEXT, ticker TEXT,
  evidence_json JSONB,
  pipeline_status TEXT, pipeline_reason TEXT, continuity TEXT,
  revenue_tag TEXT, pipeline_revenue NUMERIC, pipeline_period_end DATE,
  verdict TEXT, expected_status TEXT, expected_continuity TEXT,
  expected_revenue NUMERIC, expected_period_end DATE,
  adjudicated_at DATE, note TEXT,
  created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS gs_cik ON golden_set(cik);

-- ---------- app tables ----------
CREATE TABLE IF NOT EXISTS watchlist(
  cik TEXT PRIMARY KEY, ticker TEXT, added_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS views(
  name TEXT PRIMARY KEY, payload TEXT, created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS journal(
  id BIGSERIAL PRIMARY KEY,
  created TIMESTAMPTZ DEFAULT now(),
  title TEXT, ticker TEXT, stance TEXT, body TEXT);

CREATE TABLE IF NOT EXISTS predictions(
  id BIGSERIAL PRIMARY KEY,
  cik TEXT, as_of DATE, p_success REAL, outcome REAL, selected BOOLEAN,
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS llm_budget(
  day DATE, provider TEXT, calls INT DEFAULT 0, tokens BIGINT DEFAULT 0,
  PRIMARY KEY (day, provider));
-- ---------- idempotent column migrations for pre-existing databases ----------
ALTER TABLE companies ADD COLUMN IF NOT EXISTS screen_status TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS screened_on DATE;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS next_review_at DATE;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS reporting_continuity TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS operating_start_q TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS security_class TEXT;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS revenue_tag TEXT;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS pipeline_revenue NUMERIC;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS pipeline_period_end DATE;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS expected_revenue NUMERIC;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS expected_period_end DATE;