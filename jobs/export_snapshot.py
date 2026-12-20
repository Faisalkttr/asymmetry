"""Export Layer A from Neon: chunked, resumable, checksummed (client D9, D11).

Read-only. Needs the client's WRITTEN authorisation of the exact budget (EGRESS_BUDGET_MB) after the
scoped count. The cutoff and scope are frozen in plan.json before the first chunk. If the run
stops (budget, crash) the completed chunks stay on disk; re-run with the same directory
(workflow input resume_run_id) and it resumes after the last verified fact id.
Quarantined and dimensioned rows are exported for forensics; they never enter normal selection.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, snapshot, egress_guard, export_budget


def main():
    out = os.environ.get("SNAPSHOT_DIR", "snapshot")
    cutoff = os.environ.get("SNAPSHOT_CUTOFF")
    if not cutoff:
        raise SystemExit("SNAPSHOT_CUTOFF is required: the cutoff is frozen before the first chunk")
    phases = tuple(p.strip() for p in os.environ.get("EXPORT_PHASES", ",".join(snapshot.PHASE_ORDER)).split(",") if p.strip())
    chunk_rows = int(os.environ.get("CHUNK_ROWS") or snapshot.DEFAULT_CHUNK_ROWS)
    sc = os.environ.get("SCOPED_COUNT_JSON", "").strip()
    scoped = json.loads(sc) if sc else None
    try:                                        # BEFORE any database connection
        print(export_budget.check_export_authorized(os.environ, phases, scoped))
    except export_budget.ExportNotAuthorized as e:
        raise SystemExit(f"EXPORT NOT AUTHORISED: {e}")
    extra = dict(neon_console_before_bytes=os.environ.get("NEON_TRANSFER_BEFORE_BYTES") or None,
                 export_run_id=os.environ.get("GITHUB_RUN_ID") or None,
                 code_commit=os.environ.get("GITHUB_SHA") or None)
    try:
        with store.conn(S.neon_dsn) as c:
            meta = snapshot.export(c, out, cutoff=cutoff, phases=phases, chunk_rows=chunk_rows,
                                   meter=egress_guard.METER, extra=extra, scoped_count=scoped)
    except egress_guard.EgressBudgetExceeded as e:
        prog = json.load(open(os.path.join(out, "progress.json"))) if os.path.exists(
            os.path.join(out, "progress.json")) else {"chunks": []}
        rows = sum(c["rows"] for c in prog["chunks"])
        print(f"EXPORT STOPPED AT THE AUTHORISED BUDGET: {e}")
        print(f"{len(prog['chunks'])} verified chunks ({rows:,} rows) are kept. Nothing is lost: a "
              f"further budget authorisation lets the next run resume after the last verified id.")
        raise SystemExit(4)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    print(f"snapshot {meta['snapshot_id']} complete ({meta['complete_scope']}): {meta['total_rows']:,} rows in "
          f"{meta['chunk_count']} chunks, {meta['companies']['rows']} companies, {size/1e6:.1f} MB on disk")
    print(f"phases: {meta['rows_by_phase']} · distinct tags: {meta['distinct_tags']} · "
          f"dimensioned rows: {meta['dimensioned_rows_in_export']:,}")
    print(f"manifest sha256: {meta['manifest_sha256']}")
    if meta["reconciliation"]:
        print(f"reconciliation with the scoped count: {meta['reconciliation']}")
    print(f"egress estimate (wire): ~{(meta['wire_bytes_estimate'] or 0)/1e6:.1f} MB; metered "
          f"~{(meta['egress_estimate_bytes'] or 0)/1e6:.1f} MB")
    print("ACTION REQUIRED: read the Neon console transfer figure now and record it as the AFTER "
          "reading (runbook step 9), then restore NEON_PAUSED=true.")


if __name__ == "__main__":
    main()
