"""Export a facts snapshot from Neon: ONE budgeted read, then jobs work offline.

Read-only. Scope: active companies, undimensioned, non-quarantined, filed_at <= asof.
Output: snapshot/ (meta.json, companies.jsonl.gz, facts.jsonl.gz). Uploaded as a
GitHub Actions artifact by the workflow; consumers set FACTS_SNAPSHOT to its folder.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, snapshot, egress_guard


def main():
    out = os.environ.get("SNAPSHOT_DIR", "snapshot")
    with store.conn(S.neon_dsn) as c:
        # Neon's own meter is manual: record the console reading taken BEFORE this run
        # (workflow input) and add the AFTER reading to the runbook record.
        extra = dict(neon_console_before_bytes=os.environ.get("NEON_TRANSFER_BEFORE_BYTES") or None,
                     snapshot_run_id=os.environ.get("GITHUB_RUN_ID") or None,
                     code_commit=os.environ.get("GITHUB_SHA") or None)
        meta = snapshot.export(c, out, meter=egress_guard.METER, extra=extra)
    size = sum(os.path.getsize(os.path.join(out, f)) for f in os.listdir(out))
    print(f"snapshot written to {out}: {meta['facts']['rows']:,} fact rows, "
          f"{meta['companies']['rows']} companies, {size/1e6:.1f} MB on disk")
    print("ACTION REQUIRED: read the Neon console transfer figure now and record it as the AFTER reading (runbook step 5).")
    print(f"egress estimate: ~{(meta['egress_estimate_bytes'] or 0)/1e6:.1f} MB")


if __name__ == "__main__":
    main()
