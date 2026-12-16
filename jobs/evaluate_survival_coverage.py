"""Factor-coverage report on the active universe. READ-ONLY. No score.
Runs the survival-v1.0 engine on all active companies and aggregates the
status and band distributions, missing inputs, and real examples.
"""
import os, sys, csv
from datetime import date
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.engines import survival_rules as R

ASOF = date.today().isoformat()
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

def main():
    with store.conn(S.neon_dsn) as c:
        active = c.execute("SELECT cik, ticker FROM companies WHERE active ORDER BY ticker").fetchall()
    
    print(f"=== SURVIVAL FACTOR COVERAGE (survival-v1.0) ===")
    print(f"asof: {ASOF} | target: {len(active)} companies\n")
    
    stats = {name: Counter() for name, _ in FACTORS}
    bands = {name: Counter() for name, _ in FACTORS}
    missing = {name: Counter() for name, _ in FACTORS}
    examples = {name: {"TRIGGERED": [], "CLEARED": [], "UNKNOWN": []} for name, _ in FACTORS}
    
    for i, co in enumerate(active, 1):
        try:
            # Fetch PIT facts (reusing the logic from handcheck_survival.py)
            with store.conn(S.neon_dsn) as c:
                rows = c.execute("""
                    SELECT tag, unit, value, period_start, period_end, accession, filed_at
                    FROM facts_raw WHERE cik = %s AND filed_at <= %s""", (co["cik"], ASOF)).fetchall()
            
            fset = R.FactSet([dict(r) for r in rows], ASOF)
            
            for name, func in FACTORS:
                st = func(fset)
                stats[name][st.status] += 1
                bands[name][st.band] += 1
                for m in st.missing_inputs:
                    missing[name][m] += 1
                    
                if len(examples[name][st.status]) < 3:
                    examples[name][st.status].append({
                        "ticker": co["ticker"], "value": st.value, "band": st.band,
                        "missing": ", ".join(st.missing_inputs[:2])
                    })
        except Exception as e:
            pass # Skip engine errors for coverage count
            
        if i % 50 == 0: print(f"  {i}/{len(active)} processed...")

    print("\n=== STATUS DISTRIBUTION ===")
    print(f"{'Factor':<20} {'TRIGGERED':>10} {'CLEARED':>10} {'UNKNOWN':>10}")
    for name, _ in FACTORS:
        t, c, u = stats[name]["TRIGGERED"], stats[name]["CLEARED"], stats[name]["UNKNOWN"]
        print(f"{name:<20} {t:>10} {c:>10} {u:>10}")

    print("\n=== TOP MISSING INPUTS (across all factors) ===")
    all_missing = Counter()
    for m in missing.values(): all_missing.update(m)
    for m, count in all_missing.most_common(10):
        print(f"  {count:>5}  {m}")

    print("\n=== REAL EXAMPLES ===")
    for name, _ in FACTORS:
        print(f"\n-- {name} --")
        for status in ["TRIGGERED", "CLEARED", "UNKNOWN"]:
            exs = examples[name][status][:3]
            if exs:
                print(f"  {status}:")
                for ex in exs:
                    print(f"    {ex['ticker']:<6} val={ex['value']} band={ex['band']} missing=[{ex['missing']}]")

if __name__ == "__main__":
    main()
