"""Three-company correctness hand-check for the Quality Engine Tier 1. READ-ONLY, no score.

For each locked ticker: prints every input with period, accession, filing date and an EDGAR
link; re-computes TTM arithmetic and each ratio with plain floats in THIS file (independent of
the engine); runs quality_rules.evaluate_tier1 on the same PIT winners with the basis registry;
reports any divergence.

quality-v1.1: when the engine returns UNKNOWN for a basis reason (TTM_BASIS_MAY_DIFFER,
BASIS_MIXED_IN_AVERAGE, BASIS_REPLACEMENT_INCOMPLETE, ENTITY_CHANGE_BOUNDARY_CROSSED) and the
independent path computes a value, that is an EXPECTED policy suppression, not an arithmetic
error. It is reported as EXPECTED_BASIS_SUPPRESSED and does not count as a divergence.

The person verifying opens the EDGAR links and checks the printed numbers against the filing.
"""
import os, sys, json
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.facts_source import open_source, print_header
from asymx import eval_asof as EA
from asymx.engines import quality_rules as Q
from asymx.engines import basis as B
from asymx.engines.survival_rules import FactSet

TICKERS = ["AAOI", "AAL", "ALNT"]      # LOCKED 16 Dec 2026 before any computed value was seen
ASOF = None  # resolved in main() via asymx.eval_asof; never a module-level wall clock
ASOF_SOURCE = None
SRC = None
TAGS = list(Q.REV_TAGS) + [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC, Q.ASSETS]

BASIS_REASONS = frozenset({
    B.REASON_TTM, B.REASON_ASSETS, B.REASON_INCOMPLETE, B.REASON_BOUNDARY
})


def edgar(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/{accn}-index.htm"


def rows_for(cik):
    return SRC.rows(cik, asof=ASOF, tags=TAGS)


def latest(rows):
    """Independent PIT reduction: latest filing per (tag, start, end), undimensioned USD only.
    Form precedence: within a key, lowest form tier wins; within a tier, latest filing wins."""
    best = {}
    for r in rows:
        if r.get("dimension_key") or r["unit"] != "USD":
            continue
        k = (r["tag"], str(r["period_start"]), str(r["period_end"]))
        tier = B.form_tier(r)
        cur = best.get(k)
        if cur is None:
            best[k] = (tier, r)
        elif tier < cur[0]:
            best[k] = (tier, r)
        elif tier == cur[0] and (str(r["filed_at"]), r["accession"] or "") > (
                str(cur[1]["filed_at"]), cur[1]["accession"] or ""):
            best[k] = (tier, r)
    return [v[1] for v in best.values()]


def span(r):
    return None if r["period_start"] is None else (r["period_end"] - r["period_start"]).days + 1


def ttm(rs, tag):
    """Independent TTM: annual + current YTD - prior-year YTD.
    7-day tolerance on start and length, closest match wins, stub-shadowing excluded."""
    xs = sorted([r for r in rs if r["tag"] == tag and r["period_start"]],
                key=lambda r: r["period_end"])
    ann = [r for r in xs if 350 <= span(r) <= 380]
    if not ann:
        return None, "no annual"
    a = ann[-1]
    ytd = [r for r in xs if 75 <= span(r) <= 295
           and r["period_end"] > a["period_end"]
           and r["period_start"] > a["period_start"]
           and 0 <= (r["period_start"] - a["period_end"]).days <= 8]
    if not ytd:
        return (float(a["value"]), [a]), "annual only"
    y = max(ytd, key=lambda r: (r["period_end"], span(r)))
    pr = [r for r in xs
          if r["period_end"] < a["period_end"]
          and abs((r["period_start"] - a["period_start"]).days) <= 7
          and abs(span(r) - span(y)) <= 7]
    # Exclude candidates shadowed by a longer period ending the same day
    pr = [r for r in pr if not any(
        q["period_end"] == r["period_end"] and q["period_start"] and
        q["period_start"] < r["period_start"] and span(q) > span(r)
        for q in xs)]
    if not pr:
        return None, "prior YTD missing"
    p = min(pr, key=lambda r: (abs((r["period_start"] - a["period_start"]).days)
                               + abs(span(r) - span(y)), -r["period_end"].toordinal()))
    return (float(a["value"]) + float(y["value"]) - float(p["value"]), [a, y, p]), "ok"


CURRENT_MAX_AGE_DAYS = Q.CURRENT_MAX_AGE_DAYS


def stale(res):
    """Currency rule: a TTM whose latest leg ended more than 200 days before as-of is not current."""
    if res is None:
        return False
    last = max(r["period_end"] for r in res[1])
    return (date.fromisoformat(ASOF) - last).days > CURRENT_MAX_AGE_DAYS


def show(tag, res, why, cik):
    if res is None:
        print(f"  {tag}: UNKNOWN ({why})")
        return None
    v, parts = res
    if stale(res):
        print(f"  {tag}: NOT CURRENT (latest leg ended {max(r['period_end'] for r in parts)}, "
              f"older than {CURRENT_MAX_AGE_DAYS} days) -> treated as unavailable; "
              f"value would be {v:,.0f}")
        for r, lab in zip(parts, ("annual ", "+ current YTD ", "- prior YTD ")):
            print(f"      {lab:<14}{float(r['value']):>18,.0f}  "
                  f"{r['period_start']}..{r['period_end']}   "
                  f"filed {r['filed_at']}  {r['accession']}  {edgar(cik, r['accession'])}")
        return None
    print(f"  {tag}: TTM = {v:,.0f}  ({why})")
    for r, lab in zip(parts, ("annual ", "+ current YTD ", "- prior YTD ")):
        print(f"      {lab:<14}{float(r['value']):>18,.0f}  "
              f"{r['period_start']}..{r['period_end']}   "
              f"filed {r['filed_at']}  {r['accession']}  {edgar(cik, r['accession'])}")
    return v


def main():
    global SRC, ASOF, ASOF_SOURCE
    SRC = open_source()
    _resolved = EA.resolve_asof(snapshot_meta=getattr(getattr(SRC, "snap", None), "meta", None),
                                source_kind=SRC.kind, env=os.environ)
    ASOF, ASOF_SOURCE = _resolved["asof"], _resolved["source"]
    print_header(SRC)
    cos = {r["ticker"]: r for r in SRC.companies() if r["ticker"] in TICKERS}
    print(f"=== QUALITY TIER 1 HAND-CHECK · as-of {ASOF} (source={ASOF_SOURCE}) · locked: {', '.join(TICKERS)} ===")
    print(f"policy {Q.FORMULA_VERSION} · basis guard quality-v1.2 active")
    bad = 0
    for t in TICKERS:
        co = cos.get(t)
        if not co:
            print(f"\n##### {t}: not in companies table"); bad += 1; continue
        cik = co["cik"]
        raw = rows_for(cik)
        rs = latest(raw)
        reg = B.scan(raw, ASOF, scales={cik: Q.scales_for(FactSet(rs, ASOF))},
                     verifications=B.VERIFICATIONS)
        print(f"\n##### {t} · {co['name']} · CIK {cik} · SIC {co['sic']}")
        if len(reg):
            print(f"  basis discontinuities: {len(reg)} "
                  f"(blocking {reg.n_blocking()}, warnings non-blocking {reg.n_warning_only()})")
            for e in reg.entries():
                print(f"    {e.tag} {e.period_start or '(instant)'}..{e.period_end} "
                      f"kinds={e.kinds} status={e.status} forms={e.forms}")
                for p in e.pairs[:2]:
                    print(f"        {p['value_1']:,.0f} ({p['accession_1']}, {p['filed_1']}) vs "
                          f"{p['value_2']:,.0f} ({p['accession_2']}, {p['filed_2']}) "
                          f"ratio={p['ratio']} kind={p['kind']} blocking={p['is_blocking']}")
                print(f"        scale={e.scale_used} M={e.materiality_used} basis={e.scale_basis}")
        else:
            print("  basis discontinuities: 0")

        v = {}
        for tag in [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC]:
            res, why = ttm(rs, tag)
            v[tag] = show(tag, res, why, cik)
        rev = None
        for tag in Q.REV_TAGS:
            res, why = ttm(rs, tag)
            if res is not None:
                rev = show(tag, res, why, cik)
                break
        else:
            print("  revenue: UNKNOWN (no revenue concept yields a TTM; see lines above)")
        fy = sorted({r["period_end"] for r in rs
                     if r["tag"] == Q.NI and r["period_start"] and 350 <= span(r) <= 380})[-2:]
        assets = {pe: next((float(r["value"]) for r in rs
                            if r["tag"] == Q.ASSETS and not r["period_start"]
                            and r["period_end"] == pe), None) for pe in fy}
        a_ok = [x for x in assets.values() if x]
        print("  Assets at fiscal-year-ends: " + ", ".join(
            f"{pe}: {x:,.0f}" if x else f"{pe}: absent" for pe, x in assets.items()))

        # Independent ratios (plain-float arithmetic, no policy suppression)
        ind = {}
        if v[Q.NI] is not None and v[Q.OCF] is not None and a_ok:
            ind["accruals"] = (v[Q.NI] - v[Q.OCF]) / (sum(a_ok) / len(a_ok))
        if v[Q.NI] is not None and v[Q.NI] > 0 and v[Q.OCF] is not None \
                and not stale(ttm(rs, Q.NI)[0]):
            ind["cfo_conversion"] = v[Q.OCF] / v[Q.NI]
        if v[Q.NI] is not None and v[Q.NI] > 0 and v[Q.OCF] is not None \
                and v[Q.CAPEX] is not None and not stale(ttm(rs, Q.NI)[0]):
            ind["fcf_conversion"] = (v[Q.OCF] - v[Q.CAPEX]) / v[Q.NI]
        if v[Q.EBIT] is not None and rev and rev != 0:
            ind["operating_margin"] = v[Q.EBIT] / rev
        if v[Q.SBC] is not None and rev and rev != 0:
            ind["sbc_revenue"] = v[Q.SBC] / rev
        if v[Q.SBC] is not None and v[Q.OCF] is not None and v[Q.OCF] > 0:
            ind["sbc_cfo"] = v[Q.SBC] / v[Q.OCF]

        # Engine with basis guard
        eng = Q.evaluate_tier1(FactSet(rs, ASOF), t, basis=reg)
        emap = {"accruals": "accruals", "cfo_conversion": "cfo_conversion",
                "fcf_conversion": "fcf_conversion", "operating_margin": "operating_margin_current",
                "sbc_revenue": "sbc_revenue", "sbc_cfo": "sbc_cfo"}
        print("  --- engine vs independent re-computation ---")
        for k, ek in emap.items():
            e = eng[ek]
            iv = ind.get(k)
            ev = e["value"]
            # Expected basis suppression: engine UNKNOWN for a basis reason, independent has a value
            if e["state"] == "UNKNOWN" and iv is not None and \
                    any(r in BASIS_REASONS for r in e["reasons"]):
                print(f"  {k:<18} engine UNKNOWN (basis suppressed)  independent {round(iv, 6)}  "
                      f"EXPECTED_BASIS_SUPPRESSED  reasons={e['reasons']}")
                continue
            same = (iv is None and ev is None) or \
                   (iv is not None and ev is not None and abs(iv - ev) < 1e-9 * max(1, abs(iv)))
            if not same:
                bad += 1
            print(f"  {k:<18} engine {e['state']:<9} value "
                  f"{ev if ev is None else round(ev, 6)!s:<12}  "
                  f"independent {iv if iv is None else round(iv, 6)!s:<12} "
                  f"{'OK' if same else 'DIVERGES'}  "
                  f"flags={e['flags']} reasons={e['reasons']}")
        tr = eng["operating_margin_trend"]
        print(f"  operating margin 3y trend: {tr['state']} {tr['band']} bps={tr['value']} "
              f"flags={tr['flags']} reasons={tr['reasons']} "
              f"margins={tr['evidence'].get('margins')} periods={tr['evidence'].get('periods')}")
    print(f"\ndivergences: {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()