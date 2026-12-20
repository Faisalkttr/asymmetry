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
