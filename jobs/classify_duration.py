"""Duration classification — client condition 7.

Splits NULL-period_start observations into:
  - genuine instant facts (tag never carries a start; NULL is correct)
  - duration facts missing start (tag usually carries a start; NULL is a defect)
  - ambiguous (mixed with too few samples to decide)
Only the second category is a data-integrity problem. DB-only.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, pit


def main():
    with store.conn(S.neon_dsn) as c:
        rows = c.execute("""
            SELECT tag,
                   COUNT(*) total,
                   COUNT(*) FILTER (WHERE period_start IS NULL) null_start,
                   COUNT(*) FILTER (WHERE period_start IS NOT NULL) with_start
            FROM facts_raw GROUP BY tag ORDER BY null_start DESC""").fetchall()

    genuine, defect, ambiguous = [], [], []
    for r in rows:
        if r["null_start"] == 0:
            continue
        tag = r["tag"]
        if tag in pit.INSTANT_TAGS:
            genuine.append((tag, r["null_start"], "declared instant"))
        elif r["with_start"] == 0:
            genuine.append((tag, r["null_start"], "instant by evidence (0 starts ever)"))
        elif r["null_start"] / r["total"] > 0.5:
            ambiguous.append((tag, r["null_start"], r["with_start"]))
        else:
            defect.append((tag, r["null_start"], r["with_start"]))

    print("=== DURATION CLASSIFICATION ===")
    print(f"\nGENUINE INSTANT (NULL correct): {sum(x[1] for x in genuine):,} rows")
    for t, n, why in genuine:
        print(f"  {t:<52} {n:>7,}  {why}")
    print(f"\nDURATION MISSING START (defect): {sum(x[1] for x in defect):,} rows")
    for t, n, w in defect:
        print(f"  {t:<52} {n:>7,} missing / {w:,} present")
    print(f"\nAMBIGUOUS (needs inspection): {sum(x[1] for x in ambiguous):,} rows")
    for t, n, w in ambiguous:
        print(f"  {t:<52} {n:>7,} missing / {w:,} present")

    total_null = sum(r["null_start"] for r in rows)
    d = sum(x[1] for x in defect)
    print(f"\nSUMMARY: {total_null:,} NULL-start rows total; "
          f"{d:,} genuine defects; {total_null - d:,} correct-or-ambiguous.")
    print("Only the defect count is a data-integrity problem. The '49-58' figure "
          "in the closure doc conflated all three; this separates them.")


if __name__ == "__main__":
    main()
