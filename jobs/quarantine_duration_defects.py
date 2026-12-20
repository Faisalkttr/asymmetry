"""Quarantine duration defects — client condition 2 (recoded 2026-12-17).

History: 63 defect rows (defect tags, NULL period_start) were flagged on 14 Dec.
On 16 Dec the pre-2017 archive removed 12 of them from the hot database; they
live in the R2 archive, manifest-verified. Hot expectation is therefore 51.

The real guarantee is a PROPERTY, not a count:
    no defect-tag row with NULL period_start may sit unquarantined in facts_raw.

This job re-flags anything new, proves the property, reports the breakdown,
and warns (without failing) if the hot count drifts from 51.
DB-only. Zero credits, zero price lookups, no schema changes.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

from asymx.quarantine_rules import DEFECT_TAGS, DDL, RULE_DEFECT_NULL_START, RULE_VERSION

ORIGINAL_TOTAL = 63     # flagged 14 Dec
ARCHIVED_PRE_2017 = 12  # removed by the 16 Dec archive, verified in its manifest
HOT_EXPECTED = ORIGINAL_TOTAL - ARCHIVED_PRE_2017  # 51


def main():
    with store.conn(S.neon_dsn) as c:
        for stmt in DDL:       # client 20 Dec: future quarantines keep reason, rule version, time
            c.execute(stmt)
        flagged = c.execute("""
            UPDATE facts_raw SET quarantined = TRUE, quarantine_reason = %s,
                   quarantine_rule_version = %s, quarantined_at = now()
            WHERE tag = ANY(%s) AND period_start IS NULL
              AND COALESCE(quarantined, FALSE) = FALSE
            RETURNING cik, tag, period_end""", (RULE_DEFECT_NULL_START, RULE_VERSION,
                                                DEFECT_TAGS)).fetchall()
        c.commit()

    print("=== QUARANTINE APPLIED ===")
    print(f"newly flagged this run: {len(flagged)}")

    with store.conn(S.neon_dsn) as c:
        unquarantined = c.execute("""
            SELECT COUNT(*) n FROM facts_raw
            WHERE tag = ANY(%s) AND period_start IS NULL
              AND COALESCE(quarantined, FALSE) = FALSE""", (DEFECT_TAGS,)).fetchone()["n"]
        hot = c.execute(
            "SELECT COUNT(*) n FROM facts_raw WHERE quarantined = TRUE").fetchone()["n"]
        breakdown = c.execute("""
            SELECT tag, COUNT(*) n FROM facts_raw
            WHERE quarantined = TRUE GROUP BY tag ORDER BY n DESC""").fetchall()
        qr_rows = c.execute("SELECT COUNT(*) n FROM quarterly_revenue").fetchone()["n"]

    print(f"\nTHE PROPERTY: unquarantined defect rows remaining = {unquarantined}")
    if unquarantined != 0:
        print("  ERROR: a defect row with NULL period_start is unquarantined.")
        raise SystemExit(1)
    print("  PASS: every defect row with NULL period_start is quarantined.")

    print(f"\nhot quarantined rows: {hot} (expected {HOT_EXPECTED} = "
          f"{ORIGINAL_TOTAL} original - {ARCHIVED_PRE_2017} archived)")
    if hot != HOT_EXPECTED:
        print(f"  WARNING: drift from expectation. Reconcile against the archive "
              f"manifest before trusting downstream counts.")

    print("\nbreakdown:")
    for r in breakdown:
        print(f"  {r['tag']:<50} {r['n']:>3}")

    print(f"\nquarterly_revenue rows: {qr_rows:,}")
    print("  architectural note: the 8 defect tags are not in REV_TAGS, and the")
    print("  derivation requires period_start, so quarantined rows cannot enter")
    print("  quarterly_revenue. The flag is defence in depth, not the only wall.")

    print("\n=== QUARANTINE COMPLETE ===")


if __name__ == "__main__":
    main()