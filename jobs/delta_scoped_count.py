"""Delta scoped count (client R3): one aggregate query, filed_at window.
Includes amended/restated facts for earlier periods. Run once, restore pause."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, export_budget as EB


def main():
    after = os.environ.get("DELTA_AFTER", "2026-12-17")
    cutoff = os.environ.get("DELTA_CUTOFF", "2026-12-31")
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        ciks = [r["cik"] for r in c.execute("SELECT cik FROM companies WHERE active").fetchall()]
        counts = c.execute(EB.DELTA_COUNT_SQL, (ciks, after, cutoff)).fetchone()
    out = {k: int(counts[k]) for k in counts}
    b = EB.delta_budget(out["total_rows"])
    print("DELTA SCOPED COUNT REPORT")
    print(f"window: filed_at > {after} and filed_at <= {cutoff}")
    print(f"counts: {json.dumps(out)}")
    print(f"provisional estimate: {b['provisional_estimate_bytes']/1e6:.2f} MB")
    print(f"proposed budget (190 B/row x1.5): {b['provisional_budget_bytes']/1e6:.2f} MB")
    print(f"conservative ceiling (1000 B/row x1.2): {b['conservative_ceiling_bytes']/1e6:.2f} MB")
    with open("delta_scoped_count.json", "w") as fh:
        json.dump({**out, **b}, fh)


if __name__ == "__main__":
    main()
