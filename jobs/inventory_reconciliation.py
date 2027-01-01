"""Read-only inventory reconciliation (client R4): snapshot scope vs full facts_raw."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

QUERIES = {
 "total": "SELECT COUNT(*) n FROM facts_raw",
 "active_cik_filed_le_cutoff": """SELECT COUNT(*) n FROM facts_raw f JOIN companies c ON c.cik=f.cik
   WHERE c.active AND f.filed_at IS NOT NULL AND f.filed_at <= '2026-12-17'""",
 "inactive_cik": """SELECT COUNT(*) n FROM facts_raw f LEFT JOIN companies c ON c.cik=f.cik
   WHERE c.cik IS NULL OR NOT c.active""",
 "filed_after_cutoff": "SELECT COUNT(*) n FROM facts_raw WHERE filed_at > '2026-12-17'",
 "filed_null": "SELECT COUNT(*) n FROM facts_raw WHERE filed_at IS NULL",
 "distinct_tags_total": "SELECT COUNT(DISTINCT tag) n FROM facts_raw",
 "distinct_cik_total": "SELECT COUNT(DISTINCT cik) n FROM facts_raw",
 "active_companies": "SELECT COUNT(*) n FROM companies WHERE active",
 "total_companies": "SELECT COUNT(*) n FROM companies",
 "quarantined_total": "SELECT COUNT(*) n FROM facts_raw WHERE COALESCE(quarantined,FALSE)",
 "dimensioned_total": "SELECT COUNT(*) n FROM facts_raw WHERE COALESCE(dimension_key,'')<>''",
}


def main():
    out = {}
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        for k, q in QUERIES.items():
            out[k] = int(c.execute(q).fetchone()["n"])
    print("INVENTORY RECONCILIATION REPORT")
    for k, v in out.items():
        print(f"{k}: {v}")
    print(f"snapshot_rows: 1098620")
    print(f"gap_vs_snapshot: {out['total']-1098620}")
    with open("inventory_reconciliation.json", "w") as fh:
        json.dump(out, fh)


if __name__ == "__main__":
    main()
