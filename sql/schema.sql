CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS companies (
  cik TEXT PRIMARY KEY, ticker TEXT, name TEXT, sic TEXT, exchange TEXT,
  pipeline TEXT DEFAULT 'core',            -- 'core' | 'biotech'
  active BOOLEAN DEFAULT TRUE, added_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS facts (
  id BIGSERIAL PRIMARY KEY, cik TEXT REFERENCES companies,
  tag TEXT, val NUMERIC, unit TEXT,
  period_start DATE, period_end DATE, fy INT, fp TEXT, form TEXT,
  accession TEXT, filed DATE,              -- filed date = point-in-time anchor
  source_url TEXT, retrieved_at TIMESTAMPTZ DEFAULT now(),
  kind TEXT CHECK (kind IN ('reported','estimated','ai_extracted')),
  confidence REAL, passage TEXT,
  UNIQUE (cik, tag, period_end, fp, accession));

CREATE TABLE IF NOT EXISTS filings (
  accession TEXT PRIMARY KEY, cik TEXT, form TEXT, filed DATE,
  primary_doc TEXT, r2_key TEXT, url TEXT, processed BOOLEAN DEFAULT FALSE);

CREATE TABLE IF NOT EXISTS change_events (
  id BIGSERIAL PRIMARY KEY, cik TEXT, detected_on DATE,
  kind TEXT,                               -- stage_advance, risk_language, capacity, backlog...
  from_stage TEXT, to_stage TEXT, detail TEXT,
  accession TEXT, passage TEXT, method TEXT CHECK (method IN ('deterministic','llm')),
  confidence REAL);

CREATE TABLE IF NOT EXISTS claims (
  id BIGSERIAL PRIMARY KEY, run_id TEXT, cik TEXT, agent TEXT,
  statement TEXT, evidence_class TEXT CHECK (evidence_class IN
    ('directly_reported','derived','management_claim','third_party','analyst_estimate','ai_inference','unsupported')),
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

CREATE TABLE IF NOT EXISTS predictions (        -- calibration ledger: record EVERY candidate
  id BIGSERIAL PRIMARY KEY, cik TEXT, made_on DATE, horizon_months INT,
  p_success NUMERIC, p_permanent_loss NUMERIC, scenario_json JSONB,
  selected BOOLEAN, resolved BOOLEAN DEFAULT FALSE, outcome INT);

CREATE TABLE IF NOT EXISTS llm_budget (
  day DATE, provider TEXT, calls INT DEFAULT 0, tokens INT DEFAULT 0,
  PRIMARY KEY (day, provider));

CREATE TABLE IF NOT EXISTS section_embeddings (
  cik TEXT, accession TEXT, section TEXT, embedding vector(384),
  PRIMARY KEY (cik, accession, section));