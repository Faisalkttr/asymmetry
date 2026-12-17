"""Tier 1 coverage through the REAL engine (READ-ONLY). Replaces the proxy coverage job for the
client numbers: every state below is what quality_rules.evaluate_tier1 returns for a company
as of today, point-in-time. No thresholds changed, no scores, nothing written to the database.
Also prints flag counts, band distributions and named examples of each state.
"""
import os, sys, csv, json
from collections import Counter, defaultdict
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, storage_guard
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet

ASOF = date.today().isoformat()
TAGS = list(Q.REV_TAGS) + [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC, Q.ASSETS]
FACTORS = ["accruals", "cfo_conversion", "fcf_conversion", "operating_margin_current",
           "operating_margin_trend", "sbc_revenue", "sbc_cfo"]
STATES = Q.STATES


PROVISIONAL_PARAMETERS = [
    ("|NI| near-zero floor for the CFO/FCF ratio", "1% of TTM revenue", "in the proposal, not approved as a number"),
    ("CFO near-zero floor for SBC/CFO", "1% of TTM revenue", "implementation choice, not approved"),
    ("Accrual review flags", "> +10% / < -10% of average assets", "directional rule approved; thresholds provisional"),
    ("CFO / FCF conversion bands", "> 1.0 strong, 0.7-1.0 adequate, < 0.7 weak", "provisional"),
    ("SBC/revenue bands", "> 10% WATCH, > 20% HIGH", "provisional"),
    ("SBC/CFO bands", "> 20% WATCH, > 50% HIGH", "provisional"),
    ("Margin direction (3y)", "+/-200 bps", "provisional"),
    ("Currency window", "200 days", "provisional"),
    ("Still unset from the last review", "IC de-minimis, CFO meaningfulness floor, reconciliation materiality", "open"),
]


def primary_reason(r):
    """ONE category per non-AVAILABLE result: the first recorded reason (or flag), so the
    categories of a factor sum exactly to its UNKNOWN and PARTIAL counts."""
    if r["state"] == "AVAILABLE":
        return None
    x = r["reasons"][0] if r["reasons"] else (r["flags"][0] if r["flags"] else "unspecified")
    if "latest period ended" in x:
        return "stale: latest period older than 200 days"
    if x.endswith("no_annual"):
        return "no annual figure: " + x.split(":")[0]
    if x.endswith("prior_ytd_missing"):
        return "prior-year leg missing: " + x.split(":")[0]
    return x[:70]


def reason_table(results):
    out = {}
    for f in FACTORS:
        t = {"UNKNOWN": Counter(), "PARTIAL": Counter()}
        for tk in results:
            r = results[tk][f]
            if r["state"] in t:
                t[r["state"]][primary_reason(r)] += 1
        out[f] = t
    return out


def summarise(results):
    """results: {ticker: evaluate_tier1 dict}. Returns counts, reasons, flags, bands, examples."""
    counts = {f: Counter() for f in FACTORS}
    reasons = {f: Counter() for f in FACTORS}
    flags = {f: Counter() for f in FACTORS}
    bands = {f: Counter() for f in FACTORS}
    examples = {f: defaultdict(list) for f in FACTORS}
    for tk in sorted(results):
        for f in FACTORS:
            r = results[tk][f]
            counts[f][r["state"]] += 1
            for x in r["reasons"]:
                reasons[f][x.split(":")[-1].strip() if "latest period ended" not in x else "latest period older than 200 days"] += 1
            for x in r["flags"]:
                flags[f][x] += 1
            if r["state"] in ("AVAILABLE", "PARTIAL") and r["band"] != "NONE":
                bands[f][r["band"]] += 1
            if len(examples[f][r["state"]]) < 3:
                examples[f][r["state"]].append(tk)
    return counts, reasons, flags, bands, examples


def main():
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        cos = c.execute("SELECT cik, ticker, sic FROM companies WHERE active ORDER BY ticker").fetchall()
        raw = defaultdict(list)
        for r in c.execute("""SELECT cik, tag, unit, value, period_start, period_end, accession,
                                     filed_at, dimension_key
                              FROM facts_raw WHERE tag = ANY(%s) AND filed_at <= %s""", (TAGS, ASOF)):
            raw[r["cik"]].append(dict(r))
        db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]
    results, diag = {}, []
    for co in cos:
        f = FactSet(raw.get(co["cik"], []), ASOF)
        results[co["ticker"]] = Q.evaluate_tier1(f, co["ticker"])
        d = Q.ttm_diagnosis(f, Q.NI)
        if d:
            diag.append((co["ticker"], d))
    print(f"=== QUALITY TIER 1 COVERAGE · REAL ENGINE · as-of {ASOF} · {len(cos)} companies ===")
    print(f"formula {Q.FORMULA_VERSION} · database now: {storage_guard.describe(db)}")
    counts, reasons, flags, bands, examples = summarise(results)
    print(f"\n{'factor':<26}" + "".join(f"{s[:9]:>11}" for s in STATES) + f"{'sum':>6}")
    for f in FACTORS:
        row = counts[f]
        print(f"{f:<26}" + "".join(f"{row[s]:>11}" for s in STATES) + f"{sum(row.values()):>6}")
    print("\n=== WHY NOT AVAILABLE (top reasons per factor) ===")
    for f in FACTORS:
        print(f"  {f}: " + "; ".join(f"{k} ({n})" for k, n in reasons[f].most_common(5)))
    print("\n=== REASON RECONCILIATION (one primary reason per company; each block sums to its count) ===")
    rt = reason_table(results)
    for f in FACTORS:
        for st in ("UNKNOWN", "PARTIAL"):
            c = rt[f][st]
            if not c:
                continue
            print(f"  {f} {st} = {sum(c.values())}: " + "; ".join(f"{k} {n}" for k, n in c.most_common()))
    cc = [results[t]["cfo_conversion"] for t in results]
    nonpos = sum(1 for r in cc if r["evidence"].get("suppression_cause") == "NI_NON_POSITIVE")
    near = sum(1 for r in cc if r["evidence"].get("suppression_cause") == "NI_UNDER_1PCT_OF_REVENUE")
    print(f"\n=== CFO CONVERSION SUPPRESSION SPLIT ===")
    print(f"  NI <= 0 (rule-mandated, no decision needed): {nonpos}")
    print(f"  0 < |NI| < 1% of revenue (rests on the UNAPPROVED 1% floor): {near}")
    av = [results[t]["accruals"]["value"] for t in results if results[t]["accruals"]["value"] is not None]
    print("\n=== ACCRUAL FLAG SENSITIVITY (scored companies: %d) ===" % len(av))
    for lo in (-0.10, -0.15, -0.20):
        print(f"  value < {lo:+.2f}: {sum(1 for v in av if v < lo)}")
    for hi in (0.10, 0.20):
        print(f"  value > {hi:+.2f}: {sum(1 for v in av if v > hi)}")
    tr = [results[t]["operating_margin_trend"] for t in results if results[t]["operating_margin_trend"]["state"] != "UNKNOWN"]
    neg = sum(1 for r in tr if r["evidence"].get("both_periods_negative"))
    print(f"\n=== MARGIN TREND LEVELS === trends {len(tr)} · both periods negative (loss-making at both ends): {neg}")
    print("\n=== PROVISIONAL PARAMETERS (every band and flag count below is PROVISIONAL, thresholds not frozen) ===")
    for name, val, status in PROVISIONAL_PARAMETERS:
        print(f"  {name}: {val} [{status}]")
    print("\n=== FLAGS ===")
    for f in FACTORS:
        if flags[f]:
            print(f"  {f}: " + ", ".join(f"{k} {n}" for k, n in flags[f].most_common()))
    print("\n=== BANDS (AVAILABLE + PARTIAL with a value) · PROVISIONAL ===")
    for f in FACTORS:
        if bands[f]:
            print(f"  {f}: " + ", ".join(f"{k} {n}" for k, n in bands[f].most_common()))
    print("\n=== NAMED EXAMPLES (first three alphabetically per state) ===")
    for f in FACTORS:
        print(f"  {f}: " + " | ".join(f"{s}: {','.join(examples[f][s]) or '-'}" for s in STATES))
    print(f"\n=== NET INCOME 'prior_ytd_missing' DIAGNOSIS ({len(diag)} companies; first 12) ===")
    for tk, d in diag[:12]:
        print(f"  {tk}: annual {d['annual']} · ytd {d['ytd']} · prior-year durations seen: {d['prior_year_durations']}")
    print("\n=== CONFIRMED REITs (routed to SPECIALIST_REIT_PENDING) ===")
    for tk in sorted(Q.SPECIALIST_REIT_PENDING):
        if tk in results:
            print(f"  {tk}: " + ", ".join(f"{f}={results[tk][f]['state']}" for f in FACTORS))
    with open("quality_tier1_by_company.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ticker", "cik", "sic"] + [f"{f}_{k}" for f in FACTORS for k in ("state", "value", "band", "flags", "reasons")])
        for co in cos:
            r = results[co["ticker"]]
            w.writerow([co["ticker"], co["cik"], co["sic"]] + [x for f in FACTORS for x in (
                r[f]["state"], r[f]["value"], r[f]["band"], "|".join(r[f]["flags"]), "|".join(r[f]["reasons"]))])
    print("\nwrote quality_tier1_by_company.csv · read-only, nothing written to the database")


if __name__ == "__main__":
    main()
