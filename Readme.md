# ASYM-X · AI Asymmetric Opportunity Engine

A research pipeline that scans US stocks, detects change before consensus, tests the economics, and hands you a short list for human investigation.

**Research queue only. No automatic trading. No production opportunity ranking is authorised.**

## Status (20 December 2026)

**Offline implementation of `quality-v1.2` is accepted by the client, subject to controlled live validation after the Neon allowance resets.** Nothing in this table has run against the live database since the Neon 5 GB monthly transfer allowance was exceeded; the **Neon freeze is active** and all work is done offline.

| Area | State |
|---|---|
| Universe and raw storage (SEC EDGAR XBRL, 500 active companies, point-in-time retrieval) | Built, live |
| Survival risk engine (`survival-v1.0`) | Built and reconciled offline |
| Quality Tier 1 engine (`quality-v1.2`, seven factors) with basis-consistency guard | Built and regression-tested offline; **not live-validated** |
| Client policy decisions D1 to D11 | Implemented and regression-tested; **not live-validated** |
| Layer A input snapshot (chunked, resumable, checksummed export) | Built; not yet run live |
| Layer B output manifests (quality and survival) | Built; not yet run live |
| Baseline comparison gate | Built; first run happens after the export |
| Expectations (reverse-DCF) engine, EDGAR text extractor, AI Evidence Auditor | Built and tested offline; no workflow, not part of reset day |
| Commercial revenue | Inactive until verified component data exists; never feeds scoring or evidence coverage |
| Tier 2 / Tier 3 quality, AI reasoning agents, scenario framework | Not started |

Test suite: **529 passed, 4 skipped** (the 4 need a live database and run only after reset).

### Principles (client policy)
- Missing information never manufactures safety; a missing tag is never zero; `PARTIAL` is never upgraded.
- Quality and survival stay separate. There is no composite score.
- A basis discontinuity blocks a ratio (`UNKNOWN / TTM_BASIS_MAY_DIFFER`) rather than producing a misleading number. An unverified materiality scale gives `PARTIAL / MATERIALITY_SCALE_UNVERIFIED`.
- Every verified discontinuity carries a root-cause attribution (six-value taxonomy), evidence and a regression test.

## Operating constraints

- **Budget is $0. No paid services.** No server of our own: compute runs in GitHub Actions, state in Neon Postgres.
- Neon free plan: 5 GB public network transfer per project per month and a 1 GiB storage limit. The storage guard stops growth at 850 MB using the larger of Neon's and PostgreSQL's reading.
- `NEON_PAUSED=true` (repository variable) blocks every database workflow, the app and the library connection helper. `daily` and `storage_monitor` are disabled and **stay disabled** until the revised ingestion and network-budget controls are separately validated.
- Reset-day rules: only the single scoped COUNT is pre-authorised. The export needs the client's separate written approval of the exact budget. The budget formula (rows x 1,000 bytes x 1.20) is a proposed ceiling, not an authorisation, and the export workflow refuses without an approval reference.

See **`RUNBOOK_RESET_DAY.md`** for the exact step-by-step checklist (reset moment: 1 January 2027, 03:00 Qatar).

## How it works

1. **Ingest** SEC XBRL facts into Postgres (`facts_raw`, immutable) with form precedence (10-K/10-Q over 8-K over proxy statements).
2. **Export** a Layer A snapshot (once, resumably) so every heavy job reads a local, checksummed file instead of the database.
3. **Compute** survival and quality factors from the snapshot as of a date (`pit.py`, `FactSet`), with the basis guard checking same-period consistency.
4. **Record** a Layer B output manifest per run: snapshot id and checksum, evaluation date, policy and code version, every factor state with evidence references, and an output checksum.
5. **Compare** each run with the frozen baseline (`tests/baseline_2026-12-17.json`); the verdict is never a pass badge: exit `2` means clean but needs manual certification.

## Repository layout

| Path | Purpose |
|---|---|
| `asymx/engines/` | survival, quality, basis guard, expectations, AI auditor |
| `asymx/snapshot.py`, `facts_source.py` | Layer A export and reader (`SnapshotSource` / `DbSource`) |
| `asymx/output_manifest.py` | Layer B manifests |
| `asymx/egress_guard.py`, `storage_guard.py`, `export_budget.py` | network, storage and export-authorisation controls |
| `asymx/attribution.py`, `quarantine_rules.py` | root-cause attribution and quarantine reasons |
| `asymx/baseline_compare.py` | baseline comparison gate |
| `jobs/` | one script per workflow |
| `.github/workflows/` | manual and scheduled jobs (all database jobs are gated by `NEON_PAUSED`) |
| `sql/schema.sql` | tables (some DDL is marked INFERRED until verified after reset) |
| `app/streamlit_app.py` | dashboard (reads from the database; shows a pause banner when frozen) |
| `ARCHITECTURE_TREE.md` | file-by-file architecture; `markdown.md` design document; `Dossier.txt` dossier |

## Run the tests

```bash
pip install -r requirements.txt
env -u NEON_DSN python3 -m pytest -q
```
Tests never need the database; the 4 that do are skipped when `NEON_DSN` is unset.

## Stack

- **Data:** SEC EDGAR, FRED (macro ingest disabled by default), Twelve Data, Tiingo
- **Storage:** Neon Postgres + pgvector; S3-compatible object storage for archives
- **Compute:** GitHub Actions, Streamlit Cloud
- **AI:** Gemini, Groq, OpenRouter (Phase 3, behind the Evidence Auditor)

## Secrets and variables

### Streamlit Cloud
```toml
NEON_DSN = "postgresql://..."
NEON_PAUSED = "true"        # keep true while the freeze is active
GH_REPO = "username/repo"
GH_PAT = "github_pat_..."
```

### GitHub Actions secrets
`NEON_DSN`, `SEC_UA`, `FRED_API_KEY`, `TWELVEDATA_API_KEY`, `TIINGO_TOKEN`, `OBJ_ENDPOINT`, `OBJ_ACCESS_KEY`, `OBJ_SECRET_KEY`, `OBJ_BUCKET`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`

### GitHub Actions variables
`NEON_PAUSED` (true during the freeze), `NEON_LOGICAL_SIZE_BYTES` (Neon's logical size from the Console, entered by hand), `EGRESS_BUDGET_MB`, `ALLOW_MACRO_INGEST` (unset), `PRICE_BUDGET`, `CANDIDATE_SCAN_CAP`, `GEMINI_MODEL`, `OR_FREE_MODEL`
