# ASYM-X repository architecture and tree

Snapshot of `Faisalkttr/asymmetry` `main` at commit d8e4b75 (17 December 2026). 121 tracked files. Research pipeline, no automatic trading. No server of our own: compute runs in GitHub Actions, state lives in Neon Postgres, raw archives in object storage. Budget is $0.

## 1. Tree

```
asymmetry/
├── Readme.md                      status, stack, secrets
├── markdown.md                    design document (sources, architecture, data layer)
├── Dossier.txt                    project dossier
├── requirements.txt
│
├── sql/
│   └── schema.sql                 all tables (section 4)
│
├── app/
│   └── streamlit_app.py           thin UI (Streamlit Cloud), reads Postgres
│
├── asymx/                         library code: no job logic, no scheduling
│   ├── config.py                  settings
│   ├── store.py                   Postgres access: connect, schema init, company upserts, screening flags
│   ├── facts_store.py             raw-fact identity, duplicate policy, source-to-storage reconciliation
│   ├── storage_guard.py           storage rules as code: 800 MB / 850 MB limits, purposes incl. "exception"
│   ├── archive.py                 object-storage client (S3-compatible)
│   ├── archive_facts.py           pure helpers: archive old facts_raw rows (no DB, no network)
│   ├── pit.py                     immutable point-in-time fact selection
│   ├── quarterly.py               fiscal-quarter construction from actual period dates
│   ├── universe.py                universe qualification: stage A/B/C screens, review days
│   ├── factors.py                 typed factor-input contract (Step 2)
│   ├── schemas.py                 pydantic models for agent reports / committee decision
│   ├── scoring.py                 legacy raw score, risk-flag caps, score bands
│   ├── asymmetry.py               scenario set, expected value, asymmetry ratio, bands
│   ├── valuation.py               DCF and implied growth
│   ├── calibration.py             Brier score
│   ├── llm.py                     multi-provider LLM router (Phase 3)
│   ├── agents/
│   │   └── graph.py               agent graph (Phase 3)
│   ├── ingest/
│   │   ├── sec.py                 SEC EDGAR: companyfacts to raw rows, tag lists (TAGS, SURVIVAL_TAGS, QUALITY_TAGS)
│   │   ├── fred.py                FRED macro, vintage-aware
│   │   └── prices.py              Twelve Data and Tiingo end-of-day prices
│   └── engines/                   frozen-policy rule engines (pure functions over a FactSet)
│       ├── survival_rules.py      Survival Risk Engine, policy survival-v1.0; owns FactSet (shared TTM logic)
│       ├── survival_scorer.py     survival scorer
│       └── quality_rules.py       Quality Engine, policy quality-v1.0, Tier 1 factors
│
├── jobs/                          entry points, one per workflow (section 3)
│   ├── daily.py  weekly.py  bootstrap.py  smoke.py
│   ├── ingest / backfill:   backfill_sic.py  backfill_survival_tags.py  backfill_quality_tags.py  repair_facts.py  rebuild_quarterly.py
│   ├── universe:            requalify.py  coverage_screen.py  coverage_bias.py  diagnose.py  probe_index_format.py
│   ├── storage:             storage_monitor.py  storage_report.py  archive_readiness.py  archive_facts.py
│   ├── data integrity:      classify_duration.py  quarantine_duration_defects.py  provenance.py  verify_idempotency.py  verify_pit.py  verify_step0.py
│   ├── golden set:          golden_set.py  golden_evidence.py  golden_check.py
│   ├── survival engine:     measure_survival_coverage.py  evaluate_survival_coverage.py  handcheck_survival.py
│   └── quality engine:      measure_quality_coverage.py  measure_quality_tier1.py  handcheck_quality.py
│
├── tests/                         pytest, 220 passed / 4 skipped (DB-dependent tests skip without NEON_DSN)
│   ├── engines:   test_quality_rules  test_quality_coverage  test_survival_rules  test_survival_factors  test_survival_coverage
│   ├── data:      test_pit  test_quarterly  test_quarterly_retail  test_continuity_holes  test_fact_identity  test_duration_quarantine  test_dr001_ar_supplementary
│   ├── ingest:    test_ingest_sec  test_sec_index  test_archive_facts  test_storage_guard
│   └── other:     test_core  test_factors  test_funnel  test_universe  test_coverage_screen  test_committee_override
│
└── .github/workflows/             33 workflows, one per job plus tests (section 3)
```

## 2. Layers and dependency direction

```
   GitHub Actions (workflows)  ──runs──▶  jobs/*.py  ──imports──▶  asymx/*
                                                                     │
        ┌────────────────────────────────────────────────────────────┤
        ▼                          ▼                                   ▼
   asymx/ingest/*            asymx/engines/*                     asymx/store.py
   (SEC, FRED, prices)       quality_rules ──▶ survival_rules    facts_store.py
        │                    (FactSet: point-in-time reads,      storage_guard.py
        │                     TTM, dedupe)                       │
        └──────────────▶ Neon Postgres (sql/schema.sql) ◀────────┘
                                   ▲
                       app/streamlit_app.py (read-only UI)
```

- Library code in `asymx/` never schedules or prints reports; `jobs/` does.
- **Engines are pure.** They read facts through `FactSet` (filed on or before the as-of date, latest filing wins, dimensioned facts ignored) and return states AVAILABLE / PARTIAL / UNKNOWN / NOT_APPLICABLE. `quality_rules` imports `survival_rules.FactSet`, so a change to TTM logic affects both engines.
- Policy lives in code as frozen constants (`quality-v1.0`, `survival-v1.0`). Changing a threshold is a code change with a test, not a configuration edit.

## 3. Workflows (all manual `workflow_dispatch` unless noted)

| Group | Workflow / job | Purpose |
|---|---|---|
| Scheduled | `daily` (03:30 UTC Tue to Sat) | daily ingestion run |
| Scheduled | `storage_monitor` (07:00 UTC daily) | storage capacity check against the 800/850 MB limits |
| CI | `tests` (every push) | `pytest -q` |
| Setup | `bootstrap`, `smoke` | schema and connectivity |
| Backfill (writes) | `backfill_sic`, `backfill_survival_tags`, `backfill_quality_tags` | one-time tag backfills for the active universe; quality backfill is the 5-year, 5-tag job under the 850 MB exception |
| Repair (writes) | `repair_facts`, `rebuild_quarterly`, `requalify`, `quarantine_duration`, `classify_duration` | data fixes and re-screening |
| Storage | `archive_readiness` (read-only), `archive_facts` (export, verify, delete as separate modes), `storage_report` (read-only) | archive old `facts_raw` rows to object storage |
| Integrity | `verify_idempotency`, `verify_pit`, `verify_step0`, `provenance` | acceptance gates |
| Universe | `coverage_screen`, `coverage_bias`, `diagnose`, `probe_index_format` | screening and disclosure |
| Golden set | `golden_set`, `golden_evidence`, `golden_check` | adjudicated reference companies; `golden_check` fails on drift |
| Survival engine (read-only) | `measure_survival_coverage`, `evaluate_survival_coverage`, `handcheck_survival` | coverage and hand-checks, no score |
| Quality engine (read-only) | `measure_quality_coverage` (proxy, superseded), `measure_quality_tier1` (real engine, 500 companies), `handcheck_quality` | coverage and hand-checks, no score |

`weekly.py` is a 4-line stub with no workflow.

## 4. Database (`sql/schema.sql`, 19 tables)

| Area | Tables |
|---|---|
| Universe | `companies`, `qualification_log`, `watchlist` |
| Facts | `facts_raw` (largest table, archived by year), `fact_conflicts`, `fact_ingest_log`, `quarterly_revenue`, `filings` |
| Market and macro | `prices`, `macro` |
| SEC index | `index_probe_log`, `index_day_log` |
| Pipeline | `pipeline_status`, `llm_budget` |
| Reference | `golden_set` |
| Results | `survival_risk_results` |
| Research (Phase 3) | `views`, `journal`, `predictions` |

## 5. Standing rules enforced in code or process

- Storage: stop non-essential backfills at 800,000,000 bytes, suspend bulk ingestion at 850,000,000 (decimal bytes). Database is 817,553,408 bytes on 17 Dec.
- Read-only jobs (coverage, hand-check, report) write nothing to the database. Production-writing jobs are run by a person, not by the assistant.
- Missing information never manufactures safety; a missing tag is never zero; PARTIAL is never upgraded; no composite score and no ranking yet.
- Hand-check samples are locked by rule before results are seen.
- Pushes to `main` happen only on an explicit instruction naming the push.

## 6. Where to start, by task

| Task | Files |
|---|---|
| Change a quality factor or threshold | `asymx/engines/quality_rules.py`, `tests/test_quality_rules.py` |
| Change TTM or point-in-time reads (affects both engines) | `asymx/engines/survival_rules.py` (`FactSet`), then rerun `handcheck_*` and both coverage jobs |
| Add an ingested SEC tag | `asymx/ingest/sec.py` tag lists, a backfill job, check `storage_guard` first |
| Check storage | `jobs/storage_report.py`, `asymx/storage_guard.py` |
| See current coverage | run `measure_quality_tier1` and `evaluate_survival_coverage` |

## Operational freeze (Neon free plan, Dec 2026)

Neon's free plan allows 5 GB of network transfer per month; hitting it suspends the database. Controls in the repo:

- **`NEON_PAUSED=true`** (GitHub repository variable): every workflow that holds `NEON_DSN` is skipped, and `asymx/egress_guard.py` refuses to open any connection. Only the repository owner, on the client's instruction, may unset it.
- **Snapshot-only mode:** run `export_snapshot` once (budget `SNAPSHOT_BUDGET_MB`, default 400 MB; needs the client's one-time authorisation). Then run the quality and survival coverage jobs and the hand-checks with `snapshot_run_id` set. They read the artifact and open no database connection, even while paused.
- **`EGRESS_BUDGET_MB`** (default 50 for read-only jobs): the job stops if its own fetched volume passes the budget. Each run prints an `EGRESS_ESTIMATE` line. It is an estimate, not Neon's figure.
- **`ALLOW_MACRO_INGEST`** (unset by default): FRED/macro fetching is refused unless this is `true`, so another trigger path cannot bypass the pause.
- Do not add a workflow that holds `NEON_DSN` without the pause gate; `tests/test_egress_guard.py` fails if you do, and also requires new workflows to be classified as read-only (with a budget) or as writers.

Also: `RUNBOOK_RESET_DAY.md` (checklist for the first post-reset run), `asymx/baseline_compare.py` + `tests/baseline_2026-12-17.json` (compare mode: set `compare_baseline` on the coverage workflows; exit 3 on unexplained moves), `quality_tier1_verification_queue.csv` (aging of unverified discontinuities).
