# Reset-day runbook (Neon free-plan egress freeze)

Do not unset `NEON_PAUSED` except as step 3, and only on the client's instruction.

1. **Confirm the reset.** In the Neon console, check the project's public network transfer is back
   near zero for the new billing period (shown as starting 1 Jan 2027, 00:00 UTC / 03:00 Qatar).
2. **Record the BEFORE reading** (bytes) from the console. Write it down with the time.
3. **Authorisation check.** The client's one-time authorisation for the export (budget ceiling
   400 MB) must be on file. Unset `NEON_PAUSED` for the export run only, then set it back.
4. **Run `export_snapshot`** with the BEFORE reading as the `neon_transfer_before_bytes` input.
   Note the run id.
5. **Record the AFTER reading** from the console. The difference, not our estimate, is the real
   cost. Add before, after and difference to the run record next to `meta.json`'s
   `egress_estimate_bytes`.
6. **Set `NEON_PAUSED=true` again.**
7. **Re-run from the snapshot** (no database): `measure_quality_tier1` and
   `evaluate_survival_coverage` with `snapshot_run_id` set and `compare_baseline` ticked; then both
   hand-checks. Diff BOTH engines against `tests/baseline_2026-12-17.json` (FactSet.ttm is shared).
8. **One read-only measurement** (in the same reset window): per-table heap/index/TOAST/dead
   tuples; `COUNT(*)` of facts_raw (settles the 1,201,567 vs 1,199,014 difference); the column
   definitions of `storage_history` and `idempotency_snapshot` (compare with `sql/schema.sql`).
   **Compare-mode exit codes: `0` is not acceptance.**
   - `0` = identical to the baseline and nothing pending (will not happen on the first run).
   - `2` = **clean but NOT certified**: rows moved in the allowed direction, or known defects remain.
     Certification is a manual sign-off recorded with the output; no badge may show this as passed.
   - `3` = blocked pending investigation (wrong-direction move, unexplained move, NO_EFFECT,
     basis coupling failure, rejected explanation).
   For row-level explanations supply `BASELINE_BY_COMPANY` (the 13:55 by-company CSV) and an
   `EXPLANATIONS` JSON list of {ticker, factor, from, to, reason}; an explanation is accepted only
   if that company's baseline and current states match it. Without the CSV the report says
   "NOT VALIDATED".
9. **Re-enable `daily` last**, and only with the client's go-ahead. `ALLOW_MACRO_INGEST` stays unset.

Snapshot artifacts are kept 30 days (set at upload).
