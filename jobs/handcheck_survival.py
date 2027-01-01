"""Three-company correctness hand-check. READ-ONLY. Writes nothing, no score.

Independently re-reads point-in-time facts, re-computes TTM arithmetic, and
runs the survival_rules engine against the same facts to surface any
divergence between the raw data and the engine's verdicts.
"""
import os, sys, json
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.facts_source import open_source, print_header
from asymx import eval_asof as EA
from asymx.engines import survival_rules as R

TICKERS = ["FSLR", "BHC", "GRAL"]          # LOCKED before any verdict
ASOF = None  # resolved in main() via asymx.eval_asof; never a module-level wall clock
ASOF_SOURCE = None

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


SRC = None
CO = {}


def edgar(cik, accn):
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accn.replace('-','')}/{accn}-index.htm")


def pit_rows(cik, asof):
    """Latest filing per (tag, period) visible at asof (Python form of DISTINCT ON)."""
    best = {}
    for r in SRC.rows(cik, asof=asof, tags=ALL):
        k = (r["tag"], r["period_start"] or date.min, r["period_end"])
        if k not in best or (r["filed_at"], r["accession"] or "") > (
                best[k]["filed_at"], best[k]["accession"] or ""):
            best[k] = r
    return [best[k] for k in sorted(best)]


def dur(r):
    return None if r["period_start"] is None else (r["period_end"] - r["period_start"]).days


def ttm(rows, tag):
    """annual + current YTD - prior-year YTD."""
    rs = sorted([r for r in rows if r["tag"] == tag], key=lambda r: r["period_end"])
    if not rs:
        return None, f"{tag}: ABSENT -> UNKNOWN"
    # two rows can end on the same date (discrete quarter and cumulative YTD): take the longer one
    latest = max(rs, key=lambda r: (r["period_end"], dur(r) or 0))
    d = dur(latest)
    if d and 350 <= d <= 380:
        return latest["value"], f"{tag}: annual {latest['value']:,.0f} ({latest['period_end']})"
    prior = [r for r in rs if dur(r) == d and r["period_end"] < latest["period_end"]
             and abs((latest["period_end"] - r["period_end"]).days - 365) <= 45]
    annual = [r for r in rs if dur(r) and 350 <= dur(r) <= 380
              and r["period_end"] < latest["period_end"]]
    if not prior or not annual:
        return None, (f"{tag}: YTD {latest['value']:,.0f} d={d} but prior-YTD or annual "
                      f"missing -> UNKNOWN")
    a, p = annual[-1], prior[-1]
    val = a["value"] + latest["value"] - p["value"]
    return val, (f"{tag}: TTM = annual {a['value']:,.0f} ({a['period_end']}) "
                 f"+ YTD {latest['value']:,.0f} ({latest['period_end']}) "
                 f"- priorYTD {p['value']:,.0f} ({p['period_end']}) = {val:,.0f}")


def main():
    global SRC, CO, ASOF, ASOF_SOURCE
    SRC = open_source()
    _resolved = EA.resolve_asof(snapshot_meta=getattr(getattr(SRC, "snap", None), "meta", None),
                                source_kind=SRC.kind, env=os.environ)
    ASOF, ASOF_SOURCE = _resolved["asof"], _resolved["source"]
    CO = {c["ticker"]: c for c in SRC.companies()}
    print_header(SRC)
    print(f"HAND-CHECK  asof={ASOF} (source={ASOF_SOURCE})  policy=survival-v1.0  READ-ONLY  no score\n")
    for t in TICKERS:
        co = CO.get(t)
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
        
        # FIX: Use max() by period_end to get the LATEST cash, not the first historical one
        cash_rows = [r for r in rows if r["tag"] == "CashAndCashEquivalentsAtCarryingValue"]
        cash = float(max(cash_rows, key=lambda x: x["period_end"])["value"]) if cash_rows else None

        print("\n-- INDEPENDENT RUNWAY ARITHMETIC (verify by hand) --")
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

        # --- NEW: ENGINE VERDICTS ---
        print("-- ENGINE VERDICTS (survival-v1.0) --")
        fset = R.FactSet(rows, ASOF)
        
        liq_val, liq_flags, _ = fset.liquidity()
        print(f"  Liquidity: {float(liq_val):,.0f} USD" if liq_val else "  Liquidity: UNKNOWN")
        if liq_flags: print(f"    flags: {liq_flags}")
        
        rw = R.cash_runway(fset)
        print(f"  Runway (Op):  status={rw['operating'].status:<9} value={rw['operating'].value}  band={rw['operating'].band}")
        print(f"  Runway (FCF): status={rw['fcf'].status:<9} value={rw['fcf'].value}  band={rw['fcf'].band}")
        
        nd = R.net_debt(fset)
        print(f"  Net Debt:     status={nd.status:<9} value={nd.value}")
        if nd.evidence.get("flags"): print(f"    flags: {nd.evidence['flags']}")
        
        d12 = R.current_debt_12m(fset)
        print(f"  Debt 12m:     status={d12.status:<9} value={d12.value}")
        
        d24 = R.maturity_24m(fset)
        print(f"  Debt 24m:     status={d24.status:<9} value={d24.value}")
        
        ic = R.interest_coverage(fset)
        print(f"  Interest Cov: status={ic.status:<9} value={ic.value}  band={ic.band}")
        
        dil = R.dilution_assessment(fset)
        print(f"  Dilution:     status={dil.status:<9} value={dil.value}  band={dil.band}")
        
        pf = R.post_filing_issuance(fset)
        print(f"  Post-filing:  status={pf.status:<9} value={pf.value}  band={pf.band}")
        
        fd = R.financing_dependency(fset)
        print(f"  Financing:    status={fd.status:<9} value={fd.value}  band={fd.band}")
        print("\n")

if __name__ == "__main__":
    main()
