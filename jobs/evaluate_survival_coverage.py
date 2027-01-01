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
from asymx.facts_source import open_source, print_header
from asymx import eval_asof as EA
from asymx.engines import survival_rules as R

ASOF = None  # resolved in main() via asymx.eval_asof; never a module-level wall clock
ASOF_SOURCE = None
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
    global ASOF, ASOF_SOURCE
    src = open_source()
    _bpath = os.environ.get("COMPARE_BASELINE", "").strip()
    _base = None
    if _bpath:
        from asymx import baseline_compare as _BC
        _base = _BC.load(_bpath)
    _resolved = EA.resolve_asof(compare_baseline=_base,
                                snapshot_meta=getattr(getattr(src, "snap", None), "meta", None),
                                source_kind=src.kind, env=os.environ)
    ASOF, ASOF_SOURCE = _resolved["asof"], _resolved["source"]
    active = sorted(src.companies(), key=lambda r: r["ticker"])
    db_b = fr = None
    if src.kind == "database":
        with store.conn(S.neon_dsn) as c:
            db_b = c.execute(
                "SELECT pg_database_size(current_database())::bigint AS b"
            ).fetchone()["b"]
            fr = c.execute(
                "SELECT COUNT(*)::bigint AS n, pg_total_relation_size('facts_raw')::bigint AS b "
                "FROM facts_raw"
            ).fetchone()

    n = len(active)
    print("=== SURVIVAL FACTOR COVERAGE (survival-v1.0) ===")
    print(f"asof: {ASOF} (source={ASOF_SOURCE}) | target: {n} companies")
    print_header(src)
    if db_b is not None:
        print(f"database now: {_sizes(db_b)}")
        print(f"facts_raw: {fr['n']} rows, {fr['b']} bytes incl. indexes")
    print("reconciliation rule: TRIGGERED+CLEARED+UNKNOWN+SKIPPED+ERROR = target\n")

    stats = {name: Counter() for name, _ in FACTORS}
    bands = {name: Counter() for name, _ in FACTORS}
    missing = {name: Counter() for name, _ in FACTORS}
    examples = {name: {s: [] for s in COLUMNS} for name, _ in FACTORS}
    errors = []
    outputs = {}                                   # D8 Layer B: every conclusion, per company

    for i, co in enumerate(active, 1):
        ticker = co["ticker"]
        try:
            rows = src.rows(co["cik"], asof=ASOF)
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
                outputs.setdefault(ticker, {})[name] = dict(
                    status=status, value=getattr(st, "value", None),
                    band=getattr(st, "band", "NONE"),
                    reasons=list(getattr(st, "missing_inputs", []) or []),
                    evidence=getattr(st, "evidence", None) or {})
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

    from asymx import output_manifest as OM
    mpath = "survival_output_manifest.json"
    if os.path.exists(mpath):
        os.remove(mpath)            # fresh job workspaces never have one; a local re-run replaces
    for t, d in outputs.items():     # a factor that errored has no conclusion: record that, not a gap
        for name, _ in FACTORS:
            d.setdefault(name, dict(status="ERROR", value=None, band=None, reasons=["no conclusion"],
                                    evidence={}))
    man = OM.build(outputs, [name for name, _ in FACTORS], evaluation_date=ASOF,
                   policy_version=R.FORMULA_VERSION, calculation_version=R.FORMULA_VERSION,
                   code_commit=os.environ.get("GITHUB_SHA"),
                   snapshot_meta=(src.snap.meta if src.kind == "snapshot" else None),
                   snapshot_run_id=os.environ.get("SNAPSHOT_RUN_ID") or None,
                   universe_size=n, engine="survival", asof_source=ASOF_SOURCE)
    OM.write(mpath, man)
    OM.verify(mpath)
    print(f"wrote {mpath} · input {man['input']['kind']} · output sha256 {man[OM.CHECKSUM_FIELD][:16]}...")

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

    cmp_code = 0
    bpath = os.environ.get("COMPARE_BASELINE", "").strip()
    if bpath:
        from asymx import baseline_compare as BC
        text, cmp_code = BC.render("survival", BC.compare_survival(stats, BC.load(bpath), n), BC.load(bpath))
        print("\n" + text)

    if not reconciled:
        print("\nFATAL: factor counts do not reconcile to the universe size.")
        raise SystemExit(1)
    if errors:
        print("\nERRORS present: coverage reconciles, but engine/fetch errors must be fixed.")
        raise SystemExit(1)
    if cmp_code:
        print(f"\nBASELINE COMPARISON: exit {cmp_code} (3 blocked, 2 clean but not certified).")
        raise SystemExit(cmp_code)
    print("\n=== COVERAGE COMPLETE: reconciled, zero errors ===")


if __name__ == "__main__":
    main()
