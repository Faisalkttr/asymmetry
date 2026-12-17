"""Factor-coverage report on the active universe. READ-ONLY. No score.

Runs survival-v1.0 on every active company and reconciles every factor to the
universe size:

    TRIGGERED + CLEARED + UNKNOWN + SKIPPED + ERROR = len(active)

A company or factor that raises is counted as ERROR, never dropped. Read-only:
no writes, no price credits, no schema changes.
"""
import os
import sys
from collections import Counter
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.engines import survival_rules as R

ASOF = date.today().isoformat()
VALID = ("TRIGGERED", "CLEARED", "UNKNOWN")
COLUMNS = ("TRIGGERED", "CLEARED", "UNKNOWN", "SKIPPED", "ERROR")

FACTORS = [
    ("Runway (Op)", lambda fs: R.cash_runway(fs)["operating"]),
    ("Runway (FCF)", lambda fs: R.cash_runway(fs)["fcf"]),
    ("Debt 12m", R.current_debt_12m),
    ("Debt 24m", R.maturity_24m),
    ("Interest Cov", R.interest_coverage),
    ("Net Debt", R.net_debt),
    ("Dilution", R.dilution_assessment),
    ("Post-filing", R.post_filing_issuance),
    ("Financing", R.financing_dependency),
]


def _sizes(nbytes: int) -> str:
    return (f"{nbytes} bytes = {nbytes / 1e6:.1f} MB = {nbytes / 1048576:.1f} MiB "
            f"@ {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")


def _record_error(errors, ticker, factor, stage, exc):
    errors.append((ticker, factor, stage, type(exc).__name__, str(exc)))


def main():
    with store.conn(S.neon_dsn) as c:
        active = c.execute(
            "SELECT cik, ticker FROM companies WHERE active ORDER BY ticker"
        ).fetchall()
        db_b = c.execute(
            "SELECT pg_database_size(current_database())::bigint AS b"
        ).fetchone()["b"]
        fr = c.execute(
            "SELECT COUNT(*)::bigint AS n, pg_total_relation_size('facts_raw')::bigint AS b "
            "FROM facts_raw"
        ).fetchone()

    n = len(active)
    print("=== SURVIVAL FACTOR COVERAGE (survival-v1.0) ===")
    print(f"asof: {ASOF} | target: {n} companies")
    print(f"database now: {_sizes(db_b)}")
    print(f"facts_raw: {fr['n']} rows, {fr['b']} bytes incl. indexes")
    print("reconciliation rule: TRIGGERED+CLEARED+UNKNOWN+SKIPPED+ERROR = target\n")

    stats = {name: Counter() for name, _ in FACTORS}
    bands = {name: Counter() for name, _ in FACTORS}
    missing = {name: Counter() for name, _ in FACTORS}
    examples = {name: {s: [] for s in COLUMNS} for name, _ in FACTORS}
    errors = []

    for i, co in enumerate(active, 1):
        ticker = co["ticker"]
        try:
            with store.conn(S.neon_dsn) as c:
                rows = c.execute(
                    """
                    SELECT tag, unit, value, period_start, period_end,
                           accession, filed_at, dimension_key
                    FROM facts_raw
                    WHERE cik = %s
                      AND filed_at <= %s
                      AND COALESCE(dimension_key, '') = ''
                      AND COALESCE(quarantined, FALSE) = FALSE
                    ORDER BY tag, COALESCE(period_start, DATE '0001-01-01'),
                             period_end, filed_at, accession, value
                    """,
                    (co["cik"], ASOF),
                ).fetchall()
            fset = R.FactSet([dict(r) for r in rows], ASOF)
        except Exception as exc:
            for name, _ in FACTORS:
                stats[name]["ERROR"] += 1
                _record_error(errors, ticker, name, "FETCH", exc)
            continue

        for name, func in FACTORS:
            try:
                st = func(fset)
                status = getattr(st, "status", None)
                if status not in VALID:
                    raise ValueError(f"invalid status {status!r}")
                stats[name][status] += 1
                bands[name][getattr(st, "band", "NONE")] += 1
                for m in getattr(st, "missing_inputs", []) or []:
                    missing[name][m] += 1
                if len(examples[name][status]) < 3:
                    examples[name][status].append(
                        {"ticker": ticker,
                         "value": getattr(st, "value", None),
                         "band": getattr(st, "band", "NONE"),
                         "missing": ", ".join((getattr(st, "missing_inputs", []) or [])[:2])}
                    )
            except Exception as exc:
                stats[name]["ERROR"] += 1
                _record_error(errors, ticker, name, "FACTOR", exc)

        if i % 50 == 0:
            print(f"  {i}/{n} processed...")

    print("\n=== STATUS DISTRIBUTION ===")
    header = f"{'Factor':<20}" + "".join(f"{c:>10}" for c in COLUMNS) + f"{'sum':>8}"
    print(header)
    reconciled = True
    for name, _ in FACTORS:
        row = [stats[name][c] for c in COLUMNS]
        total = sum(row)
        if total != n:
            reconciled = False
        print(f"{name:<20}" + "".join(f"{v:>10}" for v in row) + f"{total:>8}")
    print(f"\nRECONCILIATION: {'PASS' if reconciled else 'FAIL'} "
          f"(every factor must sum to {n})")

    print("\n=== BANDS (valid states only) ===")
    for name, _ in FACTORS:
        if bands[name]:
            parts = ", ".join(f"{b} {c}" for b, c in sorted(bands[name].items()))
            print(f"  {name:<20} {parts}")

    print("\n=== TOP MISSING INPUTS (across all factors) ===")
    all_missing = Counter()
    for m in missing.values():
        all_missing.update(m)
    for m, count in all_missing.most_common(12):
        print(f"  {count:>5}  {m}")

    print("\n=== REAL EXAMPLES ===")
    for name, _ in FACTORS:
        print(f"\n-- {name} --")
        for status in COLUMNS:
            exs = examples[name][status][:3]
            if exs:
                print(f"  {status}:")
                for ex in exs:
                    print(f"    {ex['ticker']:<6} val={ex['value']} "
                          f"band={ex['band']} missing=[{ex['missing']}]")

    print(f"\n=== ERRORS (counted, not dropped): {len(errors)} ===")
    for ticker, factor, stage, kind, msg in errors[:25]:
        print(f"  {ticker:<6} {factor:<20} {stage:<7} {kind}: {msg}")
    if len(errors) > 25:
        print(f"  ... {len(errors) - 25} more")

    if not reconciled:
        print("\nFATAL: factor counts do not reconcile to the universe size.")
        raise SystemExit(1)
    if errors:
        print("\nERRORS present: coverage reconciles, but engine/fetch errors must be fixed.")
        raise SystemExit(1)
    print("\n=== COVERAGE COMPLETE: reconciled, zero errors ===")


if __name__ == "__main__":
    main()
