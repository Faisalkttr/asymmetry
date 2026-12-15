"""Three-company correctness hand-check. READ-ONLY. Writes nothing, no score.

Independently re-reads point-in-time facts and re-computes TTM arithmetic so a
human can verify inputs, periods, accessions and formulas against the filings.
Optionally compares against the engine to surface implementation divergence.
"""
import os, sys
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

TICKERS = ["FSLR", "BHC", "GRAL"]          # LOCKED before any verdict
ASOF = date.today().isoformat()

CASH = ["CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "RestrictedCashAndCashEquivalentsAtCarryingValue",
        "ShortTermInvestments", "MarketableSecuritiesCurrent"]
DEBT = ["LongTermDebt", "LongTermDebtNoncurrent", "DebtCurrent", "LongTermDebtCurrent",
        "ShortTermBorrowings", "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent"]
MAT = ["LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
       "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo"]
FLOW = ["NetCashProvidedByUsedInOperatingActivities",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "OperatingIncomeLoss", "InterestExpense", "InterestExpenseDebt"]
SHARES = ["WeightedAverageNumberOfSharesOutstandingBasic",
          "CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"]
ALL = CASH + DEBT + MAT + FLOW + SHARES


def edgar(cik, accn):
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accn.replace('-','')}/{accn}-index.htm")


def pit_rows(cik, asof):
    """Latest filing per (tag, period) visible at asof. Amendment wins only after filing."""
    with store.conn(S.neon_dsn) as c:
        return c.execute("""
            SELECT DISTINCT ON (tag, COALESCE(period_start, DATE '0001-01-01'), period_end)
                   tag, unit, value, period_start, period_end, accession, filed_at
            FROM facts_raw
            WHERE cik = %s AND filed_at <= %s AND tag = ANY(%s)
            ORDER BY tag, COALESCE(period_start, DATE '0001-01-01'), period_end,
                     filed_at DESC""", (cik, asof, ALL)).fetchall()


def dur(r):
    return None if r["period_start"] is None else (r["period_end"] - r["period_start"]).days


def ttm(rows, tag):
    """annual + current YTD - prior-year YTD. Prints components. UNKNOWN if prior missing."""
    rs = sorted([r for r in rows if r["tag"] == tag], key=lambda r: r["period_end"])
    if not rs:
        return None, f"{tag}: ABSENT -> UNKNOWN"
    latest = rs[-1]
    d = dur(latest)
    if d and 350 <= d <= 380:
        return latest["value"], f"{tag}: annual {latest['value']:,.0f} ({latest['period_end']})"
    prior = [r for r in rs if dur(r) == d and r["period_end"] < latest["period_end"]
             and abs((latest["period_end"] - r["period_end"]).days - 365) <= 45]
    annual = [r for r in rs if dur(r) and 350 <= dur(r) <= 380
              and r["period_end"] < latest["period_end"]]
    if not prior or not annual:
        return None, (f"{tag}: YTD {latest['value']:,.0f} d={d} but prior-YTD or annual "
                      f"missing -> UNKNOWN (never treat YTD as annual)")
    a, p = annual[-1], prior[-1]
    val = a["value"] + latest["value"] - p["value"]
    return val, (f"{tag}: TTM = annual {a['value']:,.0f} ({a['period_end']}) "
                 f"+ YTD {latest['value']:,.0f} ({latest['period_end']}) "
                 f"- priorYTD {p['value']:,.0f} ({p['period_end']}) = {val:,.0f}")


def main():
    print(f"HAND-CHECK  asof={ASOF}  policy=survival-v1.0  READ-ONLY  no score\n")
    for t in TICKERS:
        with store.conn(S.neon_dsn) as c:
            co = c.execute("SELECT cik, name FROM companies WHERE ticker=%s",
                           (t,)).fetchone()
        if not co:
            print(f"{t}: not found"); continue
        cik = co["cik"]
        rows = pit_rows(cik, ASOF)
        print("=" * 78)
        print(f"{t}  cik={cik}  {co['name']}")
        print("=" * 78)

        for label, tags in (("CASH / LIQUIDITY", CASH), ("DEBT", DEBT),
                            ("MATURITY SCHEDULE", MAT), ("FLOWS", FLOW), ("SHARES", SHARES)):
            print(f"\n-- {label} --")
            for tag in tags:
                rs = [r for r in rows if r["tag"] == tag]
                if not rs:
                    print(f"  {tag:<62} ABSENT (not zero)")
                    continue
                r = max(rs, key=lambda x: x["period_end"])
                age = (date.fromisoformat(ASOF) - r["period_end"]).days
                print(f"  {tag:<62} {float(r['value']):>18,.0f} {r['unit']}")
                print(f"      period {r['period_start']} -> {r['period_end']} "
                      f"d={dur(r)} age={age}d filed={r['filed_at']}")
                print(f"      accn={r['accession']}  {edgar(cik, r['accession'])}")

        print("\n-- INDEPENDENT TTM RECOMPUTATION --")
        for tag in FLOW:
            _, explanation = ttm(rows, tag)
            print(f"  {explanation}")

        ocf, _ = ttm(rows, "NetCashProvidedByUsedInOperatingActivities")
        capex, _ = ttm(rows, "PaymentsToAcquirePropertyPlantAndEquipment")
        cash = next((float(r["value"]) for r in rows
                     if r["tag"] == "CashAndCashEquivalentsAtCarryingValue"), None)
        print("\n-- RUNWAY ARITHMETIC (verify by hand) --")
        if cash is None:
            print("  cash ABSENT -> UNKNOWN")
        elif ocf is None:
            print("  OCF UNKNOWN -> operating runway UNKNOWN")
        elif float(ocf) >= 0:
            print(f"  OCF {float(ocf):,.0f} >= 0 -> NO BURN (no division)")
        else:
            m = abs(float(ocf)) / 12
            print(f"  monthly burn = |{float(ocf):,.0f}| / 12 = {m:,.0f}")
            print(f"  operating runway = {cash:,.0f} / {m:,.0f} = {cash/m:.2f} months")
        if capex is None:
            print("  capex ABSENT -> FCF runway UNKNOWN (or 'at most' operating runway)")
        print("\n  NET DEBT: DESCRIPTIVE ONLY under survival-v1.0 — no trigger.\n")


if __name__ == "__main__":
    main()
