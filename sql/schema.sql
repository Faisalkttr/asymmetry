-- ASYM-X schema — SINGLE OWNER OF STRUCTURE. App and jobs perform no DDL.
CREATE TABLE IF NOT EXISTS companies(
cik TEXT PRIMARY KEY,
ticker TEXT, name TEXT, sic TEXT, exchange TEXT,
active BOOLEAN DEFAULT FALSE,
reporting_continuity TEXT, operating_start_q TEXT, security_class TEXT,
screen_status TEXT, screened_on DATE, next_review_at DATE);
-- idempotent upgrades BEFORE any index that references added columns
ALTER TABLE companies ADD COLUMN IF NOT EXISTS screen_status TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS screened_on DATE;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS next_review_at DATE;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS reporting_continuity TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS operating_start_q TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS security_class TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS data_quality_flags TEXT;
CREATE INDEX IF NOT EXISTS companies_screen_queue
ON companies(active, next_review_at, ticker);
CREATE INDEX IF NOT EXISTS companies_ticker ON companies(ticker);
CREATE TABLE IF NOT EXISTS facts_raw(
raw_fact_id BIGSERIAL PRIMARY KEY,
cik TEXT NOT NULL, source_kind TEXT NOT NULL,
accession TEXT, taxonomy TEXT, tag TEXT NOT NULL, unit TEXT,
period_start DATE, period_end DATE, fy INT, fp TEXT, form TEXT, frame TEXT,
dimension_key TEXT NOT NULL DEFAULT '',
decimals INT, value NUMERIC, filed_at DATE, source_url TEXT,
source_context_hash TEXT NOT NULL,
ingested_at TIMESTAMPTZ DEFAULT now(), run_id TEXT);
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
-- labels nullable; key is the period itself
CREATE TABLE IF NOT EXISTS quarterly_revenue(
cik TEXT NOT NULL, fiscal_year INT, fiscal_quarter TEXT,
revenue NUMERIC, period_start DATE NOT NULL, period_end DATE NOT NULL,
accession TEXT, filed DATE, source TEXT,
updated_at TIMESTAMPTZ DEFAULT now(),
PRIMARY KEY (cik, period_start, period_end));
CREATE TABLE IF NOT EXISTS filings(
accession TEXT PRIMARY KEY, cik TEXT, form TEXT, filed DATE, url TEXT);
CREATE INDEX IF NOT EXISTS filings_cik_filed ON filings(cik, filed);
CREATE TABLE IF NOT EXISTS prices(
cik TEXT NOT NULL, trade_date DATE NOT NULL,
close DOUBLE PRECISION, volume DOUBLE PRECISION,
PRIMARY KEY (cik, trade_date));
CREATE TABLE IF NOT EXISTS macro(
series TEXT NOT NULL, asof DATE NOT NULL, obs_date DATE NOT NULL, val NUMERIC,
PRIMARY KEY (series, asof, obs_date));
CREATE TABLE IF NOT EXISTS qualification_log(
id BIGSERIAL PRIMARY KEY,
cik TEXT, as_of DATE, policy_version TEXT,
status TEXT, reason_code TEXT, stage TEXT, retryable BOOLEAN,
filters JSONB, warnings JSONB, data_quality_score REAL,
reviewed_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ql_asof ON qualification_log(as_of);
CREATE INDEX IF NOT EXISTS ql_cik_id ON qualification_log(cik, id DESC);
CREATE TABLE IF NOT EXISTS index_probe_log(
id BIGSERIAL PRIMARY KEY,
run_on DATE, attempted_date DATE, url TEXT,
http_status INT, content_type TEXT, response_bytes INT, duration_ms INT,
status_category TEXT, parsed_count INT, inserted_count INT,
error_detail TEXT, created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ipl_run ON index_probe_log(run_on DESC);
CREATE TABLE IF NOT EXISTS index_day_log(
day DATE PRIMARY KEY, status TEXT, parsed_count INT, inserted_count INT,
updated_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS pipeline_status(
id INT PRIMARY KEY DEFAULT 1,
last_success_at TIMESTAMPTZ,
latest_index_date DATE, latest_filing_observed DATE, latest_filing_inserted DATE,
index_status TEXT, universe INT, facts INT, filings INT, notes TEXT);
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
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS revenue_tag TEXT;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS pipeline_revenue NUMERIC;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS pipeline_period_end DATE;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS expected_revenue NUMERIC;
ALTER TABLE golden_set ADD COLUMN IF NOT EXISTS expected_period_end DATE;
CREATE INDEX IF NOT EXISTS gs_cik ON golden_set(cik);
CREATE TABLE IF NOT EXISTS watchlist(
cik TEXT PRIMARY KEY, ticker TEXT, added_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS views(
name TEXT PRIMARY KEY, payload TEXT, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS journal(
id BIGSERIAL PRIMARY KEY, created TIMESTAMPTZ DEFAULT now(),
title TEXT, ticker TEXT, stance TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS predictions(
id BIGSERIAL PRIMARY KEY, cik TEXT, as_of DATE, p_success REAL, outcome REAL,
selected BOOLEAN, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS llm_budget(
day DATE, provider TEXT, calls INT DEFAULT 0, tokens BIGINT DEFAULT 0,
PRIMARY KEY (day, provider));
-- Added by hand in production (used by jobs/quarantine_duration_defects.py); recorded here so fresh DBs match.
ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantined BOOLEAN DEFAULT FALSE;
-- Client 20 Dec: future quarantines record why, under which rule version, and when. Historical rows
-- stay NULL (their reason is unrecorded; the snapshot reader labels any inference as such).
ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantine_reason TEXT;
ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantine_rule_version TEXT;
ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantined_at TIMESTAMPTZ;

-- survival_risk_results removed 17 Dec 2026: present in this file but absent in production,
-- and the survival scorer is not authorised. Re-add only when the client approves scoring.
-- Production-only tables, recorded 19 Dec 2026. Column lists are INFERRED from the code that
-- reads and writes them (jobs/storage_monitor.py, jobs/verify_idempotency.py), NOT read from
-- production: during the Neon freeze no schema read was made. After the reset, compare with
-- information_schema.columns and correct any type difference before relying on this file.
CREATE TABLE IF NOT EXISTS storage_history(
id BIGSERIAL PRIMARY KEY, captured_at TIMESTAMPTZ DEFAULT now(),
db_bytes BIGINT, pct REAL, action_level TEXT, per_table JSONB);
CREATE TABLE IF NOT EXISTS idempotency_snapshot(
id BIGSERIAL PRIMARY KEY, label TEXT, hashes JSONB, counts JSONB,
created_at TIMESTAMPTZ DEFAULT now());
-- Phase 3 tables (if any) still need their as-built DDL before they can be recorded here.
