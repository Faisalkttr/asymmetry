"""Quality-engine coverage dry-run (READ-ONLY) — Step 3B, client spec 17 Dec 2026.

Per company and per quality factor: four client states (AVAILABLE / PARTIAL /
UNKNOWN / NOT_APPLICABLE) across three horizons (current TTM, 3-year trend,
5-year durability), fiscal-period alignment, latest observation date, usable
period counts, missing-data reasons, sector (SIC) and source accession plus
filing date. A missing tag is never zero. No thresholds, no ingestion,
no writes, no price calls.
"""
import os, sys, csv
from collections import Counter
from datetime import date, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store
from asymx.ingest.sec import SEC, TAGS

RECENT_DAYS = 455
ANNUAL = (350, 380)
YTD = (75, 295)
STATES = ("AVAILABLE", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE")

REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
CASH = "CashAndCashEquivalentsAtCarryingValue"
OCF = "NetCashProvidedByUsedInOperatingActivities"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
PRETAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
DEBT_ALTS = ["LongTermDebt", "LongTermDebtNoncurrent", "DebtCurrent"]

# GrossProfit and DepreciationDepletionAndAmortization are already ingested.
QUALITY_NEW_TAGS = ["CostOfRevenue", "Assets", "AccountsPayableCurrent",
                    "PropertyPlantAndEquipmentNet", PRETAX]

# role -> acceptable alternative tags (first present wins; alternatives never summed)
FACTORS = {
    "roic": [("ebit", ["OperatingIncomeLoss"]), ("pretax", [PRETAX]),
             ("tax", ["IncomeTaxExpenseBenefit"]), ("equity", ["StockholdersEquity"]),
             ("cash", [CASH]), ("debt", DEBT_ALTS)],
    "gross_margin": [("num", ["GrossProfit", "CostOfRevenue"]), ("den", REV)],
    "operating_margin": [("num", ["OperatingIncomeLoss"]), ("den", REV)],
    "cash_conversion": [("cfo", [OCF]), ("capex", [CAPEX]), ("ni", ["NetIncomeLoss"])],
    "accruals": [("ni", ["NetIncomeLoss"]), ("cfo", [OCF]), ("assets", ["Assets"]),
                 ("ar", ["AccountsReceivableNetCurrent"]), ("inv", ["InventoryNet"]),
                 ("ap", ["AccountsPayableCurrent"])],
    "sbc_burden": [("sbc", ["ShareBasedCompensation"]), ("den", REV), ("cfo", [OCF])],
    "capital_efficiency": [("den", REV), ("assets", ["Assets"]),
                           ("ppe", ["PropertyPlantAndEquipmentNet"])],
    # --- measured exactly as DEFINED in the Step 3B proposal (sections 3.1, 3.5, 3.6, 3.8) ---
    # accruals = (NI - CFO) / average total assets  (balance-sheet AR/INV/AP variant deferred)
    "accruals_def": [("ni", ["NetIncomeLoss"]), ("cfo", [OCF]), ("assets", ["Assets"])],
    # capital efficiency = revenue / average invested capital (debt + equity - excess cash)
    "capital_eff_ic_def": [("den", REV), ("equity", ["StockholdersEquity"]),
                           ("cash", [CASH]), ("debt", DEBT_ALTS)],
    # CFO conversion computes without capex
    "cfo_conversion_def": [("cfo", [OCF]), ("ni", ["NetIncomeLoss"])],
}
# factors whose debt input must follow the non-overlapping hierarchy; incomplete debt -> PARTIAL
DEBT_HIERARCHY_FACTORS = {"roic", "capital_eff_ic_def"}
RATIO_FACTORS = {"gross_margin": ("num", "den"), "operating_margin": ("num", "den"),
                 "sbc_burden": ("sbc", "den"), "capital_efficiency": ("den", "assets")}
REV_DENOMINATED = {"gross_margin", "operating_margin", "sbc_burden", "capital_efficiency",
                   "capital_eff_ic_def"}
# Narrow on purpose (16 Dec 2026): SIC 6000-6499 and the REIT/shell codes are already excluded
# from the universe by policy v1.4. Real-estate operators (65xx) and 6792/6794 (royalty land,
# patent owners) are operating businesses; their factors are computed, or UNKNOWN when a tag is missing.
FINANCIAL_SIC_RANGE = ("6000", "6499")
INAPPLICABLE_SICS = {"6738", "6770", "6798"}


def _d(s):
    y, m, dd = map(int, str(s or "")[:10].split("-"))
    return date(y, m, dd)


def is_annual(start, end):
    if not start or not end:
        return False
    return ANNUAL[0] <= (_d(end) - _d(start)).days + 1 <= ANNUAL[1]


def usd_entries(facts, tag):
    """USD entries of a us-gaap tag from a companyfacts payload.

    The unit is the KEY of the `units` dict ("USD"), not a field of each entry;
    companyfacts entries carry start/end/val/accn/fy/fp/form/filed/frame only.
    """
    units = (facts.get("us-gaap", {}).get(tag, {}) or {}).get("units", {}) or {}
    return list(units.get("USD", []))


def norm_obs(d):
    """DB rows give datetime.date, SEC JSON gives str: normalise to ISO strings
    (or None) so the two sources sort and compare together."""
    out = dict(d)
    for k in ("period_start", "period_end", "filed_at"):
        v = out.get(k)
        out[k] = str(v)[:10] if v else None
    return out


def fmt_sizes(nbytes):
    now = __import__("datetime").datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    return f"{nbytes} bytes = {nbytes/1e6:.1f} MB = {nbytes/1048576:.1f} MiB @ {now}"


def annual_points(obs, fy_ends=None):
    """Annual data points of one role.

    Flow facts (income / cash-flow) have a period_start and count when the span
    is ~1 year. Balance-sheet facts are instants (no period_start): they count
    when they fall on a fiscal-year end already established by the flow roles
    (`fy_ends`), never on a quarter end.
    """
    pts = {o["period_end"] for o in obs
           if o["period_start"] and is_annual(o["period_start"], o["period_end"])}
    if fy_ends:
        pts |= {o["period_end"] for o in obs
                if not o["period_start"] and o["period_end"] in fy_ends}
    return sorted(pts)


def ttm_derivable(obs):
    ann = [o for o in obs if o["period_start"] and is_annual(o["period_start"], o["period_end"])]
    if not ann:
        return False
    a = max(ann, key=lambda o: o["period_end"])
    ytd = [o for o in obs if o["period_start"] and not is_annual(o["period_start"], o["period_end"])
           and o["period_end"] > a["period_end"] and o["period_start"] > a["period_start"]]
    if not ytd:
        return _d(a["period_end"]) >= date.today() - timedelta(days=200) and "annual_only"
    y = max(ytd, key=lambda o: o["period_end"])
    prior = [o for o in obs if o["period_start"] == a["period_start"]
             and (_d(y["period_end"]) - _d(y["period_start"])).days
                 == (_d(o["period_end"]) - _d(o["period_start"])).days
             and o["period_end"] < a["period_end"]]
    return bool(prior)


def points_in_window(pts, years, asof):
    cut = asof - timedelta(days=365 * years)
    return [p for p in pts if _d(p) >= cut]


def na_override(factor, sic, rev_ever):
    """NOT_APPLICABLE rule table v1. Absence of a tag is UNKNOWN, never NA."""
    sic = (sic or "")
    financial = bool(sic) and (FINANCIAL_SIC_RANGE[0] <= sic <= FINANCIAL_SIC_RANGE[1]
                               or sic in INAPPLICABLE_SICS)
    if financial and factor in (
            "gross_margin", "operating_margin", "capital_efficiency", "capital_eff_ic_def"):
        return "financial/REIT/shell SIC: margin and capital-efficiency concepts inapplicable"
    if not rev_ever and factor in REV_DENOMINATED:
        return "no_revenue_in_history"
    return None


def debt_complete(have_tag):
    """Proposal 3.1 hierarchy: LongTermDebt alone, or non-current + current both present.
    have_tag(tag) -> bool. Anything less is an incomplete (lower-bound) debt figure."""
    return bool(have_tag("LongTermDebt")) or (
        bool(have_tag("LongTermDebtNoncurrent")) and bool(have_tag("DebtCurrent")))


def apply_debt_rule(states, complete):
    """AVAILABLE -> PARTIAL when debt is incomplete (IC lower bound, ROIC upper bound)."""
    out = {}
    for h, (state, reasons, depth) in states.items():
        if state == "AVAILABLE" and not complete:
            state, reasons = "PARTIAL", list(reasons) + ["debt incomplete (lower bound)"]
        out[h] = (state, reasons, depth)
    return out


def factor_state(spec_roles, have, asof, sic, rev_ever, factor):
    """have: role -> obs list (empty when absent). Returns dict per horizon."""
    na = na_override(factor, sic, rev_ever)
    out = {}
    for horizon in ("cur", "3y", "5y"):
        if na:
            out[horizon] = ("NOT_APPLICABLE", [na], 0)
            continue
        missing = [role for role, obs in have.items() if not obs]
        if missing:
            out[horizon] = ("UNKNOWN", [f"missing {r}" for r in missing], 0)
            continue
        depths = []
        misalign = []
        fy_month = None
        if "den" in have and annual_points(have["den"]):
            fy_month = _d(annual_points(have["den"])[-1]).month
        fy_ends = set()
        for obs in have.values():
            fy_ends |= set(annual_points(obs))
        for role, obs in have.items():
            pts = annual_points(obs, fy_ends)
            if fy_month and pts and _d(pts[-1]).month != fy_month:
                misalign.append(role)
            depths.append(len(pts))
        min_depth = min(depths) if depths else 0
        reasons = []
        if horizon == "cur":
            ttms = {role: ttm_derivable(obs) for role, obs in have.items()
                    if any(o["period_start"] for o in obs)}
            inst_ok = all(any(not o["period_start"] for o in obs) or annual_points(obs)
                          for obs in have.values())
            pair_ok = True
            if factor in RATIO_FACTORS:
                n, d = RATIO_FACTORS[factor]
                kn = {(o["accession"], o["period_end"]) for o in have[n]
                      if _d(o["period_end"]) >= asof - timedelta(days=RECENT_DAYS)}
                kd = {(o["accession"], o["period_end"]) for o in have[d]
                      if _d(o["period_end"]) >= asof - timedelta(days=RECENT_DAYS)}
                pair_ok = bool(kn & kd)
            annual_only = any(v == "annual_only" for v in ttms.values())
            no_ttm = any(v is False for v in ttms.values())
            if misalign:
                reasons.append("fiscal misalignment: " + ",".join(misalign))
            if not pair_ok:
                reasons.append("ratio legs not from same filing")
            if no_ttm:
                reasons.append("TTM not derivable")
            elif annual_only:
                reasons.append("current figure is annual-only")
            if misalign or not pair_ok or no_ttm or annual_only or not inst_ok:
                out[horizon] = ("PARTIAL" if (not no_ttm or annual_only) and inst_ok
                                else "PARTIAL", reasons, min_depth)
            else:
                out[horizon] = ("AVAILABLE", reasons, min_depth)
        else:
            years = 3 if horizon == "3y" else 5
            w = [len(points_in_window(annual_points(obs, fy_ends), years, asof))
                 for obs in have.values()]
            mw = min(w) if w else 0
            need = years if horizon == "5y" else 3
            if misalign:
                reasons.append("fiscal misalignment: " + ",".join(misalign))
            if mw >= need and not misalign:
                out[horizon] = ("AVAILABLE", reasons, mw)
            elif mw >= 2:
                out[horizon] = ("PARTIAL", reasons + [f"{mw} aligned annual points"], mw)
            else:
                out[horizon] = ("UNKNOWN", reasons + [f"{mw} aligned annual points"], mw)
    return out


def main():
    asof = date.today()
    with store.conn(S.neon_dsn) as c:
        companies = c.execute("SELECT cik, ticker, sic FROM companies WHERE active "
                              "ORDER BY ticker").fetchall()
        sz = c.execute("SELECT pg_total_relation_size('facts_raw')::bigint b, "
                       "COUNT(*)::bigint n FROM facts_raw").fetchone()
        db_b = c.execute("SELECT pg_database_size(current_database())::bigint b").fetchone()["b"]
    bpr = sz["b"] / max(1, sz["n"])
    all_tags = sorted({t for spec in FACTORS.values() for _, alts in spec for t in alts})
    existing = [t for t in all_tags if t in TAGS]
    candidates = [t for t in all_tags if t not in TAGS]

    obs = {}   # (cik, tag) -> list of obs dicts
    with store.conn(S.neon_dsn) as c:
        rows = c.execute("""SELECT cik, tag, period_start, period_end, accession, filed_at
                            FROM facts_raw WHERE tag = ANY(%s)
                              AND COALESCE(dimension_key,'') = '' AND unit = 'USD'""",
                         (existing,)).fetchall()
    ciks = {r["cik"] for r in companies}
    for r in rows:
        if r["cik"] in ciks:
            obs.setdefault((r["cik"], r["tag"]), []).append(norm_obs(r))
    sec = SEC(S.sec_ua)
    errors = []
    for i, co in enumerate(companies, 1):
        if not candidates:
            break
        try:
            cf = sec.companyfacts(co["cik"])
            facts = cf.get("facts", {})
            for t in candidates:
                entries = usd_entries(facts, t)
                if entries:
                    obs[(co["cik"], t)] = [norm_obs(dict(period_start=e.get("start"), period_end=e.get("end"),
                                                accession=e.get("accn"), filed_at=e.get("filed")))
                                           for e in entries if e.get("end")]
        except Exception as e:
            errors.append((co["ticker"], type(e).__name__))
        if i % 50 == 0:
            print(f"  {i}/{len(companies)} processed...")

    print("=== QUALITY COVERAGE DRY-RUN (READ-ONLY) ===")
    print(f"asof {asof} · companies {len(companies)} · states {STATES}")
    print(f"database now: {fmt_sizes(db_b)}")
    print(f"facts_raw: {sz['n']} rows, {bpr:.0f} bytes/row measured")
    print(f"tags ingested: {len(existing)} · candidates: {len(candidates)}")

    summary = {f: {h: Counter() for h in ("cur", "3y", "5y")} for f in FACTORS}
    csv_rows = []
    for co in companies:
        cik, sic = co["cik"], co["sic"]
        rev_obs = [o for role in ("den",) for o in []] or sum(
            (obs.get((cik, t), []) for t in REV), [])
        rev_ever = bool(rev_obs)
        latest = max((o for t in all_tags for o in obs.get((cik, t), [])),
                     key=lambda o: str(o["period_end"]), default=None)
        row = {"ticker": co["ticker"], "cik": cik, "sic": sic,
               "latest_obs_date": latest["period_end"] if latest else "",
               "latest_accession": latest["accession"] if latest else "",
               "latest_filed_at": latest["filed_at"] if latest else ""}
        for f, spec in FACTORS.items():
            have = {}
            for role, alts in spec:
                got = []
                for t in alts:
                    got += obs.get((cik, t), [])
                have[role] = sorted(got, key=lambda o: str(o["period_end"]))
            st = factor_state(spec, have, asof, sic, rev_ever, f)
            if f in DEBT_HIERARCHY_FACTORS:
                st = apply_debt_rule(st, debt_complete(lambda t: obs.get((cik, t))))
            for h in ("cur", "3y", "5y"):
                state, reasons, depth = st[h]
                summary[f][h][state] += 1
                row[f"{f}_{h}"] = state
                row[f"{f}_{h}_pts"] = depth
                if h == "cur":
                    row[f"{f}_computable"] = state in ("AVAILABLE", "PARTIAL")
                    row[f"{f}_reasons"] = "; ".join(reasons)
        csv_rows.append(row)

    re_sic = [c for c in companies if (c["sic"] or "")[:2] in ("65", "67")]
    print(f"\n=== REAL-ESTATE / 679x SIC NAMES FOR THE REIT DECISION ({len(re_sic)}) ===")
    print("  " + ", ".join(f"{c['ticker']}({c['sic']})" for c in re_sic))

    print("\n=== STATE DISTRIBUTION (companies) ===")
    print(f"{'factor':<20}{'horizon':<8}" + "".join(f"{s[:9]:>10}" for s in STATES))
    for f in FACTORS:
        for h in ("cur", "3y", "5y"):
            c = summary[f][h]
            print(f"{f:<20}{h:<8}" + "".join(f"{c[s]:>10}" for s in STATES))

    print("\n=== DEPTH FOR INCREMENTAL FACTORS (aligned annual points inside 5 years) ===")
    for f in ("roic", "capital_eff_ic_def"):
        pts = [int(r[f"{f}_5y_pts"]) for r in csv_rows if r[f"{f}_5y"] != "NOT_APPLICABLE"]
        print(f"{f:<22} >=5 points: {sum(p >= 5 for p in pts)} · >=4: {sum(p >= 4 for p in pts)} "
              f"· >=3: {sum(p >= 3 for p in pts)} · of {len(pts)}")

    cutoff = str(date(asof.year - 5, asof.month, min(asof.day, 28)))
    per_tag = {}
    for (c_, t), v in obs.items():
        if t in candidates:
            tot, rec = per_tag.get(t, (0, 0))
            per_tag[t] = (tot + len(v), rec + sum(1 for o in v if (o["period_end"] or "") >= cutoff))
    cand_rows = sum(v[0] for v in per_tag.values())
    rec_rows = sum(v[1] for v in per_tag.values())
    print("\n=== STORAGE IF CANDIDATES INGESTED ===")
    print(f"{'tag':<62}{'all history':>12}{'last 5y':>10}")
    for t, (tot, rec) in sorted(per_tag.items()):
        print(f"{t[:60]:<62}{tot:>12,}{rec:>10,}")
    for label, n in (("all history", cand_rows), ("last 5 years (recommended scope)", rec_rows)):
        add = int(n * bpr)
        print(f"{label}: {n:,} rows -> {fmt_sizes(add)}")
        print(f"  database would be: {fmt_sizes(db_b + add)} (limits 800 / 850 MB decimal)")
    print("No ingestion and no thresholds until this report is reviewed.")
    print(f"errors (not counted): {len(errors)}")

    with open("quality_coverage_by_company.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)
    print("wrote quality_coverage_by_company.csv")


if __name__ == "__main__":
    main()
