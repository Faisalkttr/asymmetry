# Reset-day runbook (Neon free-plan egress freeze) — client-approved sequence (19 Dec 2026)

`NEON_PAUSED=true` stays on except where a step says otherwise, and only the owner lifts it, on
the client's instruction. Only the scoped count is pre-authorised on reset day. The export needs a
separate written authorisation of the exact budget after the count is reported.

1. **Confirm the reset.** In the Neon console, check public network transfer is back near zero.
2. **Confirm storage is below the 850 MB ceiling.** The governing figure is the larger of Neon's and
   PostgreSQL's (D7). If Neon reports 850 MB or more, bulk ingestion stays suspended.
3. **Run the single scoped count.** Lift the pause for this run only; run `scoped_count` with the
   console's transfer reading (bytes) and the frozen source cutoff date.
4. **Restore `NEON_PAUSED=true` immediately.**
5. **Calculate the budget.** The report gives rows x 1,000 bytes and x 1.20 contingency, keeps 20% of
   the monthly allowance in reserve, and says whether the full scope fits.
6. **Obtain explicit client approval of the measured volume.** Sizing is not authorisation.
7. **Execute the export** in a separate controlled window, with the approved `export_budget_mb`
   (no default), the scoped count's cutoff date, and `scoped_count_json`. It is chunked and resumable
   (D11): if it stops at the budget (exit 4) the verified chunks are kept in the artifact; a further
   written authorisation lets you re-run with `resume_run_id` and it continues after the last verified
   fact id. Core facts export first; dimensioned and quarantined rows follow if the budget allows.
8. **Verify** every chunk checksum, the final row count against the scoped count, and tag and
   dimension coverage. Record the manifest.
9. **Capture Neon's after-export transfer reading** and record before, after and difference next to
   the manifest's estimate.
10. **Restore the pause.**
11. **Run coverage and hand-checks offline** from the snapshot (`snapshot_run_id`), with
    `compare_baseline` ticked. Diff BOTH engines against `tests/baseline_2026-12-17.json`.
12. **Produce the immutable versioned output snapshots** (Layer B).

**Do not re-enable `daily`.** It stays disabled until the revised ingestion and network-budget
controls are separately validated. Nothing else (table-size scans, schema reads, other counts) is
authorised on reset day; request each separately.

## Compare-mode exit codes: `0` is not acceptance
- `0` = identical to the baseline and nothing pending (will not happen on the first run).
- `2` = **clean but NOT certified**: rows moved in the allowed direction, or known defects remain.
  Certification is a manual sign-off recorded with the output; no badge may show this as passed.
- `3` = blocked pending investigation (wrong-direction move, unexplained move, NO_EFFECT,
  basis coupling failure, rejected explanation).

For row-level explanations supply `BASELINE_BY_COMPANY` (the 13:55 by-company CSV) and an
`EXPLANATIONS` JSON list of {ticker, factor, from, to, reason}. Without the CSV the report says
"NOT VALIDATED".

Snapshot artifacts are kept 30 days (set at upload).

## Storage rule (D7)
StorageUsage = max(Neon-reported, PostgreSQL-reported); the larger governs the 800 MB and 850 MB
lines. Neon's figure cannot be read from a job, so a person copies the Console "logical size" into
the repository variable `NEON_LOGICAL_SIZE_BYTES` (decimal bytes) before any job that can grow the
database runs, and refreshes it after each export or ingest. Without it the guard uses PostgreSQL's
figure alone and prints `POSTGRESQL_ONLY`, so it never implies both were checked. A malformed value
stops the job. Last measured: Neon 846.3 MB, PostgreSQL 822.2 MB, headroom 3.7 MB to 850 MB.

## Export authorisation gate (client, 20 Dec: binding)
The D3 budget formula is a proposed ceiling, not an authorisation. `export_snapshot` refuses to
open a database connection unless it is given (1) `export_authorization_ref`, a reference to the
client's separate written approval, (2) the reviewed `scoped_count_json`, and (3) an
`export_budget_mb` that is positive and not above the formula ceiling for the requested phases.
After an interrupted export, resuming needs a fresh approval in the same way.
Commercial revenue stays inactive: it never feeds quality scoring or evidence coverage.

---

# OPERATOR CHECKLIST: reset day, exact steps (supersedes nothing; implements the sequence above)

Reset moment: the Neon billing period ends **1 Jan 2027 00:00 UTC = 03:00 Qatar**. Allow time for the
Console to show it. Where: GitHub repository **Settings > Secrets and variables > Actions > Variables**
for variables; the **Actions** tab for workflows. Nothing is run before step 3.

## A. Before 1 January (do now, no database use)
1. `NEON_PAUSED` = `true` (Variables). `daily` and `storage_monitor` disabled (done, verified 20 Dec).
2. Pause the cron-job.org dispatch. Check Streamlit Cloud secrets have `NEON_PAUSED=true`. Do not press "Run now" in Streamlit.
3. Decide who writes the approval in step 8 (the client) and what reference it will carry (letter id or date).
4. Optional: commit the 13:55 UTC by-company CSV to the repo (for row-level explanations in step 14). Without it the compare report says "NOT VALIDATED" for explanations, which is allowed but weaker.

## B. Reset day
**Step 1 (about 03:05 Qatar): confirm the reset.** Neon Console > project my-first-project > Monitoring/Usage. Public network transfer must be near zero. If it still shows ~5.5 GB, STOP and wait; do nothing else.

**Step 2: record storage.** In the Console note the **logical size** in bytes. Write it down with the time. It must be below 850,000,000 bytes (last: 846.3 MB). Set the variable `NEON_LOGICAL_SIZE_BYTES` to that number. Do not run any other query to measure storage: only the scoped count is authorised.

**Step 3: record the transfer reading** (bytes) from the Console next to step 1: call it **T0**.

**Step 4: lift the pause for the count only.** Set `NEON_PAUSED` = `false`.

**Step 5: run `scoped_count`.** Actions > scoped_count > Run workflow with:
- `neon_transfer_used_bytes` = T0
- `snapshot_cutoff` = the frozen cutoff date, YYYY-MM-DD (agree it with the developer before; use the same date in step 10)
Wait for it to finish green. Open the artifact `scoped_count` and keep both files.

**Step 6: restore the pause at once.** Set `NEON_PAUSED` = `true`. Confirm it saved.

**Step 7: send the client the report** (`scoped_count_report.txt`): eligible rows, estimated bytes, allowance remaining, scope and tag coverage, expected snapshot size, recovery behaviour, plus the dimensioned and quarantined breakdown. State plainly that the formula is a proposed ceiling, not an authorisation. **Stop here until the client replies.**

**Step 8: wait for the client's written approval** of an exact budget in MB. It must be at or below the formula ceiling for the phases approved. Note its reference (from A3). Without a reference, a budget alone is refused by the gate.

**Step 9: read the Console transfer again**: **T1**, the BEFORE figure for the export.

**Step 10: lift the pause and run `export_snapshot`.** Set `NEON_PAUSED` = `false`. Actions > export_snapshot > Run workflow with:
- `export_budget_mb` = the approved number
- `export_authorization_ref` = the approval reference
- `snapshot_cutoff` = same date as step 5
- `scoped_count_json` = paste the whole contents of `scoped_count.json`
- `neon_transfer_before_bytes` = T1
- `export_phases` = `core,dimensioned,quarantined` (or only `core` if the client approved core only; the budget must then fit core's ceiling)
- `chunk_rows` = 10000, `resume_run_id` empty

**Step 11: resuming an interrupted export.** Completed chunks are retained with per-chunk SHA-256 checksums. Re-dispatch `export_snapshot` with the same approval reference and budget plus `resume_run_id` = the stopped run. `check_resume_authorized` (`export_budget.py`) verifies the resume: **no fresh authorisation required** provided projected total stays within the approved budget and the reference is unchanged. A resume projected to exceed the budget (incl. exit code 4 at the ceiling), or presenting a different reference, is a new export: stop, report, obtain fresh written approval before any connection opens. Do NOT raise the budget yourself.

**Step 12: when it finishes green, restore the pause immediately.** `NEON_PAUSED` = `true`. Read the Console transfer: **T2**. Record T0, T1, T2, T2 minus T1 (actual), and the manifest's estimate.

**Step 13: verify the export.** Open the job log: it must show the manifest sha256, "complete (full)" (or the approved scope), reconciliation matches the scoped count, tag coverage matches. Any "NOT accepted" message means the export is rejected: report it, do not use the snapshot. Note the run id (this is the `snapshot_run_id`).

**Step 14: offline runs** (these use no database and work while paused). For each of `measure_quality_tier1`, `evaluate_survival_coverage`, `handcheck_quality`, `handcheck_survival`: Run workflow with `snapshot_run_id` = the run id from step 13. For quality and survival also tick `compare_baseline`. Each uploads a Layer B output manifest.

**Step 15: read the compare result.** Exit code 0 will not happen on the first run. 2 = clean but not certified (normal: needs the client's manual sign-off). 3 = blocked: stop and send to the developer. Expected effects from D1, D6, D10 and Decision A are listed as expected moves needing explanation.

**Step 16: package for the client:** the complete export manifest, T0/T1/T2 transfer usage, baseline comparison reports, and the versioned Layer B manifests (`quality_tier1_output_manifest.json`, `survival_output_manifest.json`).

## C. Never on reset day
Do not re-enable `daily` or `storage_monitor`. Do not run `quarantine_duration`, `backfill_*`, `bootstrap`, `requalify` or any other database workflow. Do not run the 4 live-database tests. Do not use the Streamlit dashboard against the live database. The expectations engine and the EDGAR text job have no workflow and are not part of reset day. Production opportunity ranking is not authorised.

## D. If something goes wrong
- A job fails or the Console shows a surprise: set `NEON_PAUSED` = `true` first, then report. Never retry a database job without understanding why it failed.
- Transfer reading higher than the budget plus the allowance rule allows: pause and report.
