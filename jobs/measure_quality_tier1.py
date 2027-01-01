"""Tier 1 coverage through the REAL engine (READ-ONLY). Replaces the proxy coverage job for the
client numbers: every state below is what quality_rules.evaluate_tier1 returns for a company
as of today, point-in-time. No thresholds changed, no scores, nothing written to the database.
Also prints flag counts, band distributions and named examples of each state.

quality-v1.1: runs the basis-consistency scan on pre-reduction rows (the PIT reduction
discards superseded observations, which are exactly what the guard must compare), then
passes the registry to evaluate_tier1. Sub-material warnings do not block; only factors
whose legs cross an unresolved discontinuity are suppressed.
"""
import os, sys, csv, json
from collections import Counter, defaultdict
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx import storage_guard
from asymx.facts_source import open_source, print_header
from asymx import eval_asof as EA
from asymx.engines import quality_rules as Q
from asymx.engines import basis as B
from asymx.engines.survival_rules import FactSet

ASOF = None  # resolved in main() via asymx.eval_asof; never a module-level wall clock
ASOF_SOURCE = None
TAGS = list(Q.REV_TAGS) + [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC, Q.ASSETS]
FACTORS = ["accruals", "cfo_conversion", "fcf_conversion", "operating_margin_current",
           "operating_margin_trend", "sbc_revenue", "sbc_cfo"]
STATES = Q.STATES

PROVISIONAL_PARAMETERS = [
    ("Basis discontinuity ratio", "1.5x (absolute values)",
     "APPROVED 19 Dec quality-v1.2 (D1-D11) · PROVISIONAL_UNVALIDATED"),
    ("Basis materiality (relative)", "M = max($100,000, 0.5% x Scale)",
     "APPROVED AS PROVISIONAL 18 Dec Decision A · PROVISIONAL_UNVALIDATED"),
    ("Basis zero tolerance (ZERO_TOLERANCE_USD)", "$1,000",
     "DEVELOPER PROPOSAL · PROVISIONAL_UNVALIDATED · awaiting client approval"),
    ("Basis magnitude blocking, mixed-materiality pairs", "pair-based (both sides >= M)",
     "DECISION D PENDING (pair-based vs difference-based)"),
    ("Near-zero NI floor (CFO/FCF ratio)", "1% of TTM revenue",
     "APPROVED 17 Dec Decision 2 · PROVISIONAL_UNVALIDATED"),
    ("Near-zero CFO floor (SBC/CFO)", "1% of TTM revenue",
     "APPROVED 17 Dec Decision 2 · PROVISIONAL_UNVALIDATED"),
    ("CFO meaningfulness absolute floor", "$1,000,000",
     "APPROVED 17 Dec Decision 3 · PROVISIONAL_UNVALIDATED"),
    ("Invested-capital de-minimis (Tier 2/3)", "$10,000,000",
     "APPROVED 17 Dec Decision 3 · PROVISIONAL_UNVALIDATED"),
    ("IC reconciliation materiality (Tier 2/3)", "20% of financing-side IC",
     "APPROVED 17 Dec Decision 3 · PROVISIONAL_UNVALIDATED"),
    ("Accrual review flags", "> +10% / < -10% of average assets",
     "APPROVED 17 Dec Decision 1 (directional rule)"),
    ("Accrual implausible-magnitude guard", "|accruals| > 100% of average assets",
     "APPROVED 17 Dec Decision 1"),
    ("Margin-trend magnitude guard", "+/-100,000 bps",
     "APPROVED 17 Dec Decision 1"),
    ("CFO / FCF conversion bands", "> 1.0 strong, 0.7-1.0 adequate, < 0.7 weak",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
    ("SBC/revenue bands", "> 10% WATCH, > 20% HIGH",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
    ("SBC/CFO bands", "> 20% WATCH, > 50% HIGH",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
    ("Margin direction (3y)", "+/-200 bps",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
    ("Currency window", "200 days",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
    ("Minimum trend history", "3 aligned annual observations",
     "APPROVED AS PROVISIONAL 17 Dec Decision 5"),
]


def primary_reason(r):
    """ONE category per non-AVAILABLE result: the first recorded reason (or flag), so the
    categories of a factor sum exactly to its UNKNOWN and PARTIAL counts."""
    if r["state"] == "AVAILABLE":
        return None
    if r["state"] == "NOT_APPLICABLE":
        return "SPECIALIST_REIT_PENDING" if "SPECIALIST_REIT_PENDING" in r["flags"] else "not_applicable"
    x = r["reasons"][0] if r["reasons"] else (r["flags"][0] if r["flags"] else "unspecified")
    if "latest period ended" in x:
        return "stale: latest period older than 200 days"
    if x.endswith("no_annual"):
        return "no annual figure: " + x.split(": ")[0]
    if x.endswith("prior_ytd_missing"):
        return "prior-year leg missing: " + x.split(": ")[0]
    return x[:70]


def reason_table(results):
    out = {}
    for f in FACTORS:
        t = {s: Counter() for s in ("UNKNOWN", "PARTIAL", "NOT_APPLICABLE")}
        for tk in results:
            r = results[tk][f]
            if r["state"] in t:
                t[r["state"]][primary_reason(r)] += 1
        out[f] = t
    return out


def summarise(results):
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
                reasons[f]["latest period older than 200 days"
                           if "latest period ended" not in x else "latest period older than 200 days"] += 1
            for x in r["flags"]:
                flags[f][x] += 1
            if r["state"] in ("AVAILABLE", "PARTIAL") and r["band"] != "NONE":
                bands[f][r["band"]] += 1
            if len(examples[f][r["state"]]) < 3:
                examples[f][r["state"]].append(tk)
    return counts, reasons, flags, bands, examples


def self_check(results, counts, rt, n):
    """Fail loudly if any invariant the client requires is broken."""
    problems = []
    for f in FACTORS:
        if sum(counts[f].values()) != n:
            problems.append(f"{f}: row sums to {sum(counts[f].values())}, expected {n}")
        for st in ("UNKNOWN", "PARTIAL", "NOT_APPLICABLE"):
            block, header = sum(rt[f][st].values()), counts[f][st]
            if block != header:
                problems.append(f"{f} {st}: reason block sums to {block}, header says {header}")
    return problems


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
    print_header(src)
    cos = sorted(src.companies(), key=lambda r: r["ticker"])
    raw = src.all_rows(asof=ASOF, tags=TAGS)
    db = None
    if src.kind == "database":
        with store.conn(S.neon_dsn) as c:
            db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]

    results, diag, regs = {}, [], {}
    for co in cos:
        rows = raw.get(co["cik"], [])
        selected, _ = __import__("asymx.pit", fromlist=["select_asof"]).select_asof(rows, ASOF)
        f = FactSet(list(selected.values()), ASOF)
        reg = B.scan(rows, ASOF, scales={co["cik"]: Q.scales_for(f)}, verifications=B.VERIFICATIONS)
        regs[co["ticker"]] = reg
        results[co["ticker"]] = Q.evaluate_tier1(f, co["ticker"], basis=reg, cik=co["cik"])
        d = Q.ttm_diagnosis(f, Q.NI)
        if d:
            diag.append((co["ticker"], d))

    n = len(cos)
    print(f"=== QUALITY TIER 1 COVERAGE · REAL ENGINE · as-of {ASOF} (source={ASOF_SOURCE}) · {n} companies ===")
    print(f"formula {Q.FORMULA_VERSION} · database now: "
          + (storage_guard.describe(db) if db is not None else "not read (snapshot run)"))
    counts, reasons, flags, bands, examples = summarise(results)
    rt = reason_table(results)

    print(f"\n{'factor':<26}" + "".join(f"{s[:9]:>11}" for s in STATES) + f"{'sum':>6}")
    for f in FACTORS:
        row = counts[f]
        print(f"{f:<26}" + "".join(f"{row[s]:>11}" for s in STATES) + f"{sum(row.values()):>6}")

    print("\n=== BASIS-CONSISTENCY GUARD (quality-v1.2) ===")
    flagged = {t: reg for t, reg in regs.items() if len(reg)}
    print(f"  companies with a same-period discontinuity: {len(flagged)}")
    print(f"  total discontinuous economic keys: {sum(len(reg) for reg in flagged.values())}")
    print(f"    of which blocking: {sum(r.n_blocking() for r in flagged.values())}")
    print(f"    warnings (non-blocking, never suppress a calculation): "
          f"{sum(r.n_warning_only() for r in flagged.values())}")
    for t in sorted(flagged)[:10]:
        reg = flagged[t]
        for e in reg.entries()[:3]:
            print(f"    {t} {e.tag} {e.period_start or '(instant)'}..{e.period_end} kinds={e.kinds} status={e.status} "
                  f"scale={e.scale_used} M={e.materiality_used} basis={e.scale_basis}")
    blocked = [(t, f) for t in results for f in FACTORS
               if any(x in results[t][f]["reasons"] for x in
                      (B.REASON_TTM, B.REASON_ASSETS, B.REASON_INCOMPLETE, B.REASON_BOUNDARY))]
    print(f"  calculations suppressed by dependency: {len(blocked)}")
    for t, f in sorted(blocked)[:20]:
        print(f"    {t} · {f} · {results[t][f]['reasons']}")

    # ---- verification queue aging: every unverified discontinuity, so reviews cannot rot ----
    asof_d = date.fromisoformat(ASOF)
    from asymx import attribution as AT
    co_cik = {c["ticker"]: c["cik"] for c in cos}
    queue = []
    for t, reg in sorted(regs.items()):
        for e in reg.entries():
            if e.status != B.UNVERIFIED:
                continue
            seen = [max(str(p["filed_1"]), str(p["filed_2"])) for p in e.pairs]
            first_visible = min(seen) if seen else ""
            days = (asof_d - date.fromisoformat(first_visible[:10])).days if first_visible else ""
            blocking = any(k != B.FLAG_WARNING_SUB_MATERIAL for k in e.kinds)
            queue.append((t, e.tag, e.period_start or "(instant)", e.period_end, "|".join(e.kinds),
                          "blocking" if blocking else "warning", first_visible, days,
                          "|".join(AT.causes_for(co_cik.get(t, ""), e.tag, e.period_start, e.period_end))))
    nblock = sum(1 for q in queue if q[5] == "blocking")
    print(f"\n=== VERIFICATION QUEUE · UNVERIFIED_DISCONTINUITY: {len(queue)} "
          f"(blocking {nblock}, warnings {len(queue) - nblock}) ===")
    print("  days open = days since the conflicting later filing became visible in our data")
    for q in sorted((q for q in queue if q[5] == "blocking"), key=lambda q: -(q[7] or 0))[:40]:
        print(f"  {q[0]:<6} {q[1]} {q[2]}..{q[3]} {q[4]} first visible {q[6]} · {q[7]} days open")
    if nblock > 40:
        print(f"  ... {nblock - 40} more blocking (see quality_tier1_verification_queue.csv)")
    with open("quality_tier1_verification_queue.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ticker", "tag", "period_start", "period_end", "kinds", "blocking",
                    "first_visible_filed", "days_open", "attributed_causes"])
        w.writerows(queue)

    print("\n=== WHY NOT AVAILABLE (top reasons per factor) ===")
    for f in FACTORS:
        print(f"  {f}: " + "; ".join(f"{k} ({n})" for k, n in reasons[f].most_common(5)))

    print("\n=== REASON RECONCILIATION (one primary reason per company; each block sums to its count) ===")
    for f in FACTORS:
        for st in ("UNKNOWN", "PARTIAL", "NOT_APPLICABLE"):
            c = rt[f][st]
            if not c:
                continue
            print(f"  {f} {st} = {sum(c.values())}: " + "; ".join(f"{k} {n}" for k, n in c.most_common()))

    cc = [results[t]["cfo_conversion"] for t in results]
    nonpos = sum(1 for r in cc if r["evidence"].get("suppression_cause") == "NI_NON_POSITIVE")
    near = sum(1 for r in cc if r["evidence"].get("suppression_cause") == "NI_UNDER_1PCT_OF_REVENUE")
    print(f"\n=== CFO CONVERSION SUPPRESSION SPLIT ===")
    print(f"  NI <= 0 (rule-mandated, no decision needed): {nonpos}")
    print(f"  0 < |NI| < 1% of revenue (1% floor, approved Decision 2): {near}")

    av = [results[t]["accruals"]["value"] for t in results
          if results[t]["accruals"]["value"] is not None]
    print(f"\n=== ACCRUAL FLAG SENSITIVITY (scored companies: {len(av)}) ===")
    for lo in (-0.10, -0.15, -0.20):
        print(f"  value < {lo:+.2f}: {sum(1 for v in av if v < lo)}")
    for hi in (0.10, 0.20):
        print(f"  value > {hi:+.2f}: {sum(1 for v in av if v > hi)}")

    tr = [results[t]["operating_margin_trend"] for t in results
          if results[t]["operating_margin_trend"]["state"] in ("AVAILABLE", "PARTIAL")]
    na_tr = sum(1 for t in results
                if results[t]["operating_margin_trend"]["state"] == "NOT_APPLICABLE")
    neg = sum(1 for r in tr if r["evidence"].get("both_periods_negative"))
    print(f"\n=== MARGIN TREND LEVELS === trends {len(tr)} (+ {na_tr} NOT_APPLICABLE excluded) · both periods negative: {neg}")

    print("\n=== BASIS MATERIALITY EVIDENCE (Decision A) ===")
    print(f"  M = max(${B.BASE_MATERIALITY_USD:,.0f}, {B.RELATIVE_MATERIALITY_PCT*100}% x Scale); "
          f"ratio threshold {B.RATIO_THRESHOLD}x; zero tolerance ${B.ZERO_TOLERANCE_USD:,.0f}")
    for cat in ("revenue", "assets", "revenue_or_assets"):
        print(f"  scale = {cat}: " + ", ".join(sorted(t for t, c in B.SCALE_CATEGORIES.items() if c == cat)))
    print("  scale (D6, IMPLEMENTED, quality-v1.2): taken from the SAME historical period as the key:")
    print("  annual revenue of the fiscal year (a revenue tag other than the one in dispute), else total")
    print("  assets at the nearest balance-sheet date. A disputed figure never sets its own threshold.")
    print("  Otherwise the CURRENT scale is used and labelled CURRENT_FALLBACK; with no scale at all the")
    print("  $100,000 floor applies. Anything not PERIOD_MATCHED is MATERIALITY_SCALE_UNVERIFIED (D10):")
    print("  a computable factor becomes PARTIAL; a blocking discontinuity stays UNKNOWN / TTM_BASIS_MAY_DIFFER.")
    basis_tally = Counter(e.scale_basis for reg in regs.values() for e in reg.entries())
    n_unv = sum(1 for reg in regs.values() for e in reg.entries() if not e.scale_verified)
    print("  scale basis across flagged keys: " + (", ".join(
        f"{k} {n}" for k, n in sorted(basis_tally.items())) or "none flagged"))
    print(f"  flagged keys with MATERIALITY_SCALE_UNVERIFIED: {n_unv}")
    print("\n=== PARAMETER STATUS (see Decision log 17 Dec 2026) ===")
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
        w.writerow(["ticker", "cik", "sic", "basis_discontinuities"]
                   + [f"{f}_{k}" for f in FACTORS for k in ("state", "value", "band", "flags", "reasons")])
        for co in cos:
            r = results[co["ticker"]]
            w.writerow([co["ticker"], co["cik"], co["sic"], r["basis_discontinuities"]]
                       + [x for f in FACTORS for x in (
                           r[f]["state"], r[f]["value"], r[f]["band"],
                           "|".join(r[f]["flags"]), "|".join(r[f]["reasons"]))])

    cmp_code = 0
    bpath = os.environ.get("COMPARE_BASELINE", "").strip()
    if bpath:
        from asymx import baseline_compare as BC
        base = BC.load(bpath)
        text, cmp_code = BC.render("quality", BC.compare_quality(
            counts, (len(flagged), sum(len(r) for r in flagged.values())), base, n), base)
        print("\n" + text)
        bcsv = os.environ.get("BASELINE_BY_COMPANY", "").strip()
        if bcsv:
            claims = json.load(open(os.environ["EXPLANATIONS"])) if os.environ.get("EXPLANATIONS") else []
            rows_e, summ = BC.validate_explanations(
                claims, BC.load_states(bcsv, FACTORS), BC.states_from_results(results, FACTORS), FACTORS)
            print("\n" + BC.render_explanations(rows_e, summ))
            if any(r[1] == "REJECTED" for r in rows_e):
                cmp_code = 3
        else:
            print("\n" + BC.render_explanations([], {}, validated=False))

    problems = self_check(results, counts, rt, n)
    print("\n=== SELF-CHECK ===")
    if problems:
        for p in problems:
            print(f"  FAIL: {p}")
        print("wrote quality_tier1_by_company.csv · RECONCILIATION FAILED")
        raise SystemExit(1)
    print("  PASS: every factor row sums to the universe; every reason block sums to its state count; "
          "NOT_APPLICABLE kept out of UNKNOWN/PARTIAL blocks.")
    print("wrote quality_tier1_by_company.csv · read-only, nothing written to the database")
    from asymx import output_manifest as OM
    mpath = "quality_tier1_output_manifest.json"
    if os.path.exists(mpath):
        os.remove(mpath)            # a fresh job workspace never has one; a local re-run replaces
    man = OM.build(results, FACTORS, evaluation_date=ASOF, policy_version=Q.FORMULA_VERSION,
                   calculation_version=Q.FORMULA_VERSION,
                   code_commit=os.environ.get("GITHUB_SHA"),
                   snapshot_meta=(src.snap.meta if src.kind == "snapshot" else None),
                   snapshot_run_id=os.environ.get("SNAPSHOT_RUN_ID") or None,
                   universe_size=n, asof_source=ASOF_SOURCE)
    OM.write(mpath, man)
    OM.verify(mpath)
    print(f"wrote {mpath} · input {man['input']['kind']} · output sha256 {man[OM.CHECKSUM_FIELD][:16]}...")
    if cmp_code:
        raise SystemExit(cmp_code)


if __name__ == "__main__":
    main()