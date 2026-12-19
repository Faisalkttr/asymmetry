"""The single authorised reset-day COUNT (client D3): one aggregate query, a few bytes of egress.
Prints the six items the client requires before any export budget is authorised.
Run once, then restore NEON_PAUSED=true immediately."""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, export_budget as EB


def main():
    cutoff = os.environ.get("SNAPSHOT_CUTOFF") or dt.date.today().isoformat()
    used = os.environ.get("NEON_TRANSFER_USED_BYTES", "").strip()
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        ciks = [r["cik"] for r in c.execute("SELECT cik FROM companies WHERE active").fetchall()]
        counts = c.execute(EB.COUNT_SQL, (ciks, cutoff)).fetchone()
    r = EB.size(counts, used_bytes=int(used) if used else None)
    try:
        from asymx import snapshot
        resumable = bool(getattr(snapshot, "RESUMABLE", False))
    except Exception:
        resumable = False
    print(EB.render(r, cutoff, resumable))
    import json
    with open('scoped_count.json', 'w') as fh:
        json.dump({k: int(counts[k]) for k in ('total_rows', 'undimensioned_rows', 'dimensioned_rows', 'quarantined_rows', 'distinct_tags')}, fh)
    print('wrote scoped_count.json (paste its contents into the export workflow input scoped_count_json)')


if __name__ == "__main__":
    main()
