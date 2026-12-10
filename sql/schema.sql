-- ASYM-X complete schema
-- Run once in Neon SQL Editor. Safe to re-run (IF NOT EXISTS).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS companies (
  cik TEXT PRIMARY KEY, ticker TEXT, name TEXT, sic TEXT, exchange TEXT,
  pipeline TEXT DEFAULT 'core', active BOOLEAN DEFAULT TRUE,
  added_at TIMESTAMPTZ DEFAULT now(),
  reporting_continuity TEXT, operating_start_q TEXT, security_class TEXT);

CREATE TABLE IF NOT EXISTS facts (
  id BIGSERIAL PRIMARY KEY, cik TEXT REFERENCES companies,
  tag TEXT, val NUMERIC, unit TEXT,
  period_start DATE, period_end DATE, fy INT, fp TEXT, form TEXT,
  accession TEXT, filed DATE, source_url TEXT, retrieved_at TIMESTAMPTZ DEFAULT now(),
  kind TEXT CHECK (kind IN ('reported','estimated','ai_extracted')),
  confidence REAL, passage TEXT,
  UNIQUE (cik, tag, period_end, fp, accession));

CREATE TABLE IF NOT EXISTS filings (
  accession TEXT PRIMARY KEY, cik TEXT, form TEXT, filed DATE,
  primary_doc TEXT, r2_key TEXT, url TEXT, processed BOOLEAN DEFAULT FALSE);

CREATE TABLE IF NOT EXISTS change_events (
  id BIGSERIAL PRIMARY KEY, cik TEXT, detected_on DATE,
  kind TEXT, from_stage TEXT, to_stage TEXT, detail TEXT,
  accession TEXT, passage TEXT, method TEXT CHECK (method IN ('deterministic','llm')),
  confidence REAL);

CREATE TABLE IF NOT EXISTS claims (
  id BIGSERIAL PRIMARY KEY, run_id TEXT, cik TEXT, agent TEXT,
  statement TEXT, evidence_class TEXT CHECK (evidence_class IN
    ('directly_reported','derived','management_claim','third_party',
     'analyst_estimate','ai_inference','unsupported')),
  source_url TEXT, passage TEXT, material BOOLEAN DEFAULT TRUE);

CREATE TABLE IF NOT EXISTS scores (
  cik TEXT, asof DATE, factors JSONB, raw NUMERIC, capped NUMERIC,
  ar NUMERIC, ev NUMERIC, caps_applied JSONB, band TEXT,
  PRIMARY KEY (cik, asof));

CREATE TABLE IF NOT EXISTS decisions (
  run_id TEXT PRIMARY KEY, cik TEXT, decided_on DATE,
  decision TEXT CHECK (decision IN
    ('REJECT','MONITOR','RESEARCH','PRIORITY_RESEARCH','THESIS_DETERIORATING','NO_RANK')),
  dossier_md TEXT, invalidation TEXT, unresolved JSONB);

CREATE TABLE IF NOT EXISTS predictions (
  id BIGSERIAL PRIMARY KEY, cik TEXT, made_on DATE, horizon_months INT,
  p_success NUMERIC, p_permanent_loss NUMERIC, scenario_json JSONB,
  selected BOOLEAN, resolved BOOLEAN DEFAULT FALSE, outcome INT);

CREATE TABLE IF NOT EXISTS llm_budget (
  day DATE, provider TEXT, calls INT DEFAULT 0, tokens INT DEFAULT 0,
  PRIMARY KEY (day, provider));

CREATE TABLE IF NOT EXISTS section_embeddings (
  cik TEXT, accession TEXT, section TEXT, embedding vector(384),
  PRIMARY KEY (cik, accession, section));

CREATE TABLE IF NOT EXISTS prices(
  cik TEXT, trade_date DATE, close NUMERIC, volume NUMERIC,
  PRIMARY KEY (cik, trade_date));

CREATE TABLE IF NOT EXISTS macro(
  series TEXT, asof DATE, obs_date DATE, val NUMERIC,
  PRIMARY KEY (series, asof, obs_date));

CREATE TABLE IF NOT EXISTS qualification_log(
  id BIGSERIAL PRIMARY KEY, cik TEXT, as_of DATE, policy_version TEXT,
  status TEXT, reason_code TEXT, stage TEXT, retryable BOOLEAN,
  filters JSONB, warnings JSONB, data_quality_score NUMERIC,
  reviewed_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ql_cik ON qualification_log(cik, as_of);

CREATE TABLE IF NOT EXISTS quarterly_revenue(
  cik TEXT, fiscal_year INT, fiscal_quarter INT, period_start DATE,
  period_end DATE, duration_days INT, revenue_value NUMERIC,
  revenue_concept TEXT, derivation_type TEXT, source_accession TEXT,
  filed_date DATE, continuity_segment INT, confidence REAL,
  PRIMARY KEY (cik, fiscal_year, fiscal_quarter));

CREATE TABLE IF NOT EXISTS journal(
  id SERIAL PRIMARY KEY, created TIMESTAMPTZ DEFAULT now(),
  title TEXT NOT NULL, ticker TEXT, stance TEXT, body TEXT);

CREATE TABLE IF NOT EXISTS watchlist(
  cik TEXT PRIMARY KEY, ticker TEXT, added TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS views(
  id SERIAL PRIMARY KEY, name TEXT UNIQUE, payload TEXT,
  created TIMESTAMPTZ DEFAULT now());
