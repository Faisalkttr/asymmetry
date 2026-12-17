"""Three-company correctness hand-check for the Quality Engine Tier 1. READ-ONLY, no score.

For each locked ticker: prints every input with period, accession, filing date and an EDGAR
link; re-computes TTM arithmetic and each ratio with plain floats in THIS file (independent of
the engine); runs quality_rules.evaluate_tier1 on the same facts; reports any divergence.
The person verifying opens the EDGAR links and checks the printed numbers against the filing.
"""
import os, sys, json
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet

TICKERS = ["AAOI", "AAL", "ALNT"]      # LOCKED 16 Dec 2026 before any computed value was seen
ASOF = date.today().isoformat()
TAGS = list(Q.REV_TAGS) + [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC, Q.ASSETS]


def edgar(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-','')}/{accn}-index.htm"


def rows_for(cik):
    with store.conn(S.neon_dsn) as c:
        return [dict(r) for r in c.execute(
            """SELECT tag, unit, value, period_start, period_end, accession, filed_at, dimension_key
               FROM facts_raw WHERE cik=%s AND tag = ANY(%s) AND filed_at <= %s""",
            (cik, TAGS, ASOF)).fetchall()]


def latest(rows):
    """Independent PIT reduction: latest filing per (tag, start, end), undimensioned USD only."""
    best = {}
    for r in rows:
        if r.get("dimension_key") or r["unit"] != "USD":
            continue
        k = (r["tag"], str(r["period_start"]), str(r["period_end"]))
        if k not in best or (str(r["filed_at"]), r["accession"] or "") > (str(best[k]["filed_at"]), best[k]["accession"] or ""):
            best[k] = r
    return list(best.values())


def span(r):
    return None if r["period_start"] is None else (r["period_end"] - r["period_start"]).days + 1


def ttm(rs, tag):
    xs = sorted([r for r in rs if r["tag"] == tag and r["period_start"]], key=lambda r: r["period_end"])
    ann = [r for r in xs if 350 <= span(r) <= 380]
    if not ann:
        return None, "no annual"
    a = ann[-1]
    # cumulative YTD starts right after the annual period ended (a discrete quarter does not)
    ytd = [r for r in xs if 75 <= span(r) <= 295 and r["period_end"] > a["period_end"]
           and 0 <= (r["period_start"] - a["period_end"]).days <= 8]
    if not ytd:
        return (float(a["value"]), [a]), "annual only"
    y = max(ytd, key=lambda r: (r["period_end"], span(r)))
    pr = [r for r in xs if r["period_start"] == a["period_start"] and span(r) == span(y) and r["period_end"] < a["period_end"]]
    if not pr:
        return None, "prior YTD missing"
    p = pr[-1]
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
        print(f"  {tag}: NOT CURRENT (latest leg ended {max(r['period_end'] for r in parts)}, older than "
              f"{CURRENT_MAX_AGE_DAYS} days) -> treated as unavailable; value would be {v:,.0f}")
        for r, lab in zip(parts, ("annual", "+ current YTD", "- prior YTD")):
            print(f"      {lab:<14}{float(r['value']):>18,.0f}  {r['period_start']}..{r['period_end']}  "
                  f"filed {r['filed_at']}  {r['accession']}  {edgar(cik, r['accession'])}")
        return None
    print(f"  {tag}: TTM = {v:,.0f}  ({why})")
    for r, lab in zip(parts, ("annual", "+ current YTD", "- prior YTD")):
        print(f"      {lab:<14}{float(r['value']):>18,.0f}  {r['period_start']}..{r['period_end']}  "
              f"filed {r['filed_at']}  {r['accession']}  {edgar(cik, r['accession'])}")
    return v


def main():
    with store.conn(S.neon_dsn) as c:
        cos = {r["ticker"]: r for r in c.execute(
            "SELECT cik, ticker, name, sic FROM companies WHERE ticker = ANY(%s)", (TICKERS,)).fetchall()}
    print(f"=== QUALITY TIER 1 HAND-CHECK · as-of {ASOF} · locked: {', '.join(TICKERS)} ===")
    bad = 0
    for t in TICKERS:
        co = cos.get(t)
        if not co:
            print(f"\n##### {t}: not in companies table"); bad += 1; continue
        cik = co["cik"]
        raw = rows_for(cik)
        rs = latest(raw)
        print(f"\n##### {t} · {co['name']} · CIK {cik} · SIC {co['sic']}")
        v = {}
        for tag in [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC]:
            res, why = ttm(rs, tag)
            v[tag] = show(tag, res, why, cik)
        rev = None
        for tag in Q.REV_TAGS:
            res, why = ttm(rs, tag)
            if res is not None:
                rev = show(tag, res, why, cik); break
        else:
            print("  revenue: UNKNOWN (no revenue concept yields a TTM; see lines above)")
        fy = sorted({r["period_end"] for r in rs if r["tag"] == Q.NI and r["period_start"] and 350 <= span(r) <= 380})[-2:]
        assets = {pe: next((float(r["value"]) for r in rs if r["tag"] == Q.ASSETS and not r["period_start"] and r["period_end"] == pe), None) for pe in fy}
        a_ok = [x for x in assets.values() if x]
        print(f"  Assets at fiscal-year-ends: " + ", ".join(f"{pe}: {x:,.0f}" if x else f"{pe}: absent" for pe, x in assets.items()))
        # independent ratios
        ind = {}
        if v[Q.NI] is not None and v[Q.OCF] is not None and a_ok:
            ind["accruals"] = (v[Q.NI] - v[Q.OCF]) / (sum(a_ok) / len(a_ok))
        if v[Q.NI] not in (None, 0) and v[Q.OCF] is not None and v[Q.NI] > 0 and (rev is None or abs(v[Q.NI]) >= 0.01 * rev):
            ind["cfo_conversion"] = v[Q.OCF] / v[Q.NI]
            if v[Q.CAPEX] is not None:
                ind["fcf_conversion"] = (v[Q.OCF] - v[Q.CAPEX]) / v[Q.NI]
        if v[Q.EBIT] is not None and rev:
            ind["operating_margin"] = v[Q.EBIT] / rev
        if v[Q.SBC] is not None and rev:
            ind["sbc_revenue"] = v[Q.SBC] / rev
        if v[Q.SBC] is not None and v[Q.OCF] and v[Q.OCF] > 0 and (not rev or v[Q.OCF] >= 0.01 * rev):
            ind["sbc_cfo"] = v[Q.SBC] / v[Q.OCF]      # revenue absent -> computed, engine marks PARTIAL
        eng = Q.evaluate_tier1(FactSet(raw, ASOF), t)
        emap = {"accruals": "accruals", "cfo_conversion": "cfo_conversion", "fcf_conversion": "fcf_conversion",
                "operating_margin": "operating_margin_current", "sbc_revenue": "sbc_revenue", "sbc_cfo": "sbc_cfo"}
        print("  --- engine vs independent re-computation ---")
        for k, ek in emap.items():
            e = eng[ek]
            iv = ind.get(k)
            ev = e["value"]
            same = (iv is None and ev is None) or (iv is not None and ev is not None and abs(iv - ev) < 1e-9 * max(1, abs(iv)))
            if not same:
                bad += 1
            print(f"  {k:<18} engine {e['state']:<9} value {ev if ev is None else round(ev, 6)!s:<12} "
                  f"independent {iv if iv is None else round(iv, 6)!s:<12} {'OK' if same else 'DIVERGES'} "
                  f"flags={e['flags']} reasons={e['reasons']}")
        tr = eng["operating_margin_trend"]
        print(f"  operating margin 3y trend: {tr['state']} {tr['band']} bps={tr['value']} flags={tr['flags']} "
              f"reasons={tr['reasons']} margins={tr['evidence'].get('margins')} periods={tr['evidence'].get('periods')}")
    print(f"\ndivergences: {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
