"""Three-company correctness hand-check for the Quality Engine Tier 1. READ-ONLY, no score.

For each locked ticker: prints every input with period, accession, filing date and an EDGAR
link; re-computes TTM arithmetic and each ratio with plain floats in THIS file (independent of
the engine); runs quality_rules.evaluate_tier1 on the same PIT winners; reports any divergence.

quality-v1.1: the independent recomputation does NOT apply the basis guard (it is a separate
code path), so a divergence on a basis-blocked company is expected and correct. The engine
comparison runs on the same winners, with the registry passed in.
"""
import os, sys, json
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, pit
from asymx.engines import quality_rules as Q
from asymx.engines import basis as B
from asymx.engines.survival_rules import FactSet

TICKERS = ["AAOI", "AAL", "ALNT"]      # LOCKED 16 Dec 2026 before any computed value was seen
ASOF = date.today().isoformat()
TAGS = list(Q.REV_TAGS) + [Q.NI, Q.OCF, Q.CAPEX, Q.EBIT, Q.SBC, Q.ASSETS]


def edgar(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/{accn}-index.htm"


def rows_for(cik):
    with store.conn(S.neon_dsn) as c:
        return [dict(r) for r in c.execute(
            """SELECT tag, unit, value, period_start, period_end, accession, filed_at, dimension_key, form
               FROM facts_raw WHERE cik=%s AND tag = ANY(%s) AND filed_at <= %s""",
            (cik, TAGS, ASOF)).fetchall()]


def latest(rows):
    """Independent PIT reduction: latest filing per (tag, start, end), undimensioned USD only."""
    best = {}
    for r in rows:
        if r.get("dimension_key") or r["unit"] != "USD":
            continue
        k = (r["tag"], str(r["period_start"]), str(r["period_end"]))
        if k not in best or (str(r["filed_at"]), r["accession"] or "") > (
                str(best[k]["filed_at"]), best[k]["accession"] or ""):
            best[k] = r
    return list(best.values())


def span(r):
    return None if r["period_start"] is None else (r["period_end"] - r["period_start"]).days + 1


def ttm(rs, tag):
    xs = sorted([r for r in rs if r["tag"] == tag and r["period_start"]],
                key=lambda r: r["period_end"])
    ann = [r for r in xs if 350 <= span(r) <= 380]
    if not ann:
        return None, "no annual"
    a = ann[-1]
    ytd = [r for r in xs if 75 <= span(r) <= 295
           and r["period_end"] > a["period_end"]
           and r["period_start"] > a["period_start"]]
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
        for r, lab in zip(parts, ("annual ", "+ current YTD ", "- prior YTD ")):
            print(f"      {lab:<14}{float(r['value']):>18,.0f}  {r['period_start']}..{r['period_end']}   "
                  f"filed {r['filed_at']}  {r['accession']}  {edgar(cik, r['accession'])}")
        return None
    print(f"  {tag}: TTM = {v:,.0f} ({why})")
    for r, lab in zip(parts, ("annual ", "+ current YTD ", "- prior YTD ")):
        print(f"      {lab:<14}{float(r['value']):>18,.0f}  {r['period_start']}..{r['period_end']}   "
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
        reg = B.scan(raw, ASOF, verifications=B.VERIFICATIONS)
        print(f"\n##### {t} · {co['name']} · CIK {cik} · SIC {co['sic']}")
        if len(reg):
            print(f"  basis dis