# True fiscal-quarter normalization from raw XBRL duration facts.
# Q1 reported; Q2 = H1 - Q1; Q3 = 9M - H1; Q4 = FY - 9M (when no standalone exists).
from datetime import date, timedelta

DUR = {"quarter": (75, 105), "half": (165, 200), "ninemo": (255, 295), "annual": (350, 380)}
REV_CONCEPTS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]

def _d(s):
    y, m, dd = map(int, s.split("-")); return date(y, m, dd)

def _cls(days):
    for k, (lo, hi) in DUR.items():
        if lo <= days <= hi: return k
    return None

def quarterly_series(cf):
    raw = []
    for concept in REV_CONCEPTS:
        for unit in cf.get("facts", {}).get("us-gaap", {}).get(concept, {}).get("units", {}).values():
            for e in unit:
                if e.get("form") not in ("10-Q", "10-K") or "start" not in e or e.get("dim"):
                    continue
                days = (_d(e["end"]) - _d(e["start"])).days + 1
                c = _cls(days)
                if c:
                    raw.append((REV_CONCEPTS.index(concept), dict(
                        fy=e.get("fy"), fp=e.get("fp"), cls=c, start=e["start"], end=e["end"],
                        days=days, val=float(e["val"]), concept=concept,
                        accn=e.get("accn"), filed=e.get("filed"))))
    best = {}
    for prio, f in raw:
        k = (f["fy"], f["fp"], f["cls"])
        if k not in best or prio < best[k][0]:
            best[k] = (prio, f)
    by = {k: v[1] for k, v in best.items()}
    series = {}
    for fy in sorted({f["fy"] for f in by.values() if f["fy"]}):
        q1, q2r, h1 = by.get((fy, "Q1", "quarter")), by.get((fy, "Q2", "quarter")), by.get((fy, "Q2", "half"))
        q3r, n9, q4r, fyf = (by.get((fy, "Q3", "quarter")), by.get((fy, "Q3", "ninemo")),
                             by.get((fy, "Q4", "quarter")), by.get((fy, "FY", "annual")))
        def put(fq, val, deriv, src, start):
            if src is None or val is None: return
            series[(fy, fq)] = dict(fiscal_year=fy, fiscal_quarter=fq, period_start=start,
                period_end=src["end"], duration_days=src["days"], revenue_value=val,
                revenue_concept=src["concept"], derivation_type=deriv,
                source_accession=src["accn"], filed_date=src["filed"])
        put(1, q1["val"] if q1 else None, "reported_quarter", q1, q1["start"] if q1 else None)
        q1v = series.get((fy, 1), {}).get("revenue_value")
        if q2r: put(2, q2r["val"], "reported_quarter", q2r, q2r["start"])
        elif h1 and q1v is not None:
            put(2, h1["val"] - q1v, "derived_from_ytd", h1, (_d(q1["end"]) + timedelta(days=1)).isoformat())
        h1v = series.get((fy, 2), {}).get("revenue_value")
        if q3r: put(3, q3r["val"], "reported_quarter", q3r, q3r["start"])
        elif n9 and h1v is not None:
            put(3, n9["val"] - h1v, "derived_from_ytd", n9, (_d(h1["end"]) + timedelta(days=1)).isoformat())
        n9v = series.get((fy, 3), {}).get("revenue_value")
        if q4r: put(4, q4r["val"], "reported_quarter", q4r, q4r["start"])
        elif fyf and n9v is not None:
            put(4, fyf["val"] - n9v, "derived_q4_from_annual", fyf, (_d(n9["end"]) + timedelta(days=1)).isoformat())
    return series

def continuity(series):
    """Heuristic v1: detect a shell/predecessor zero-revenue prefix (Vertiv-type)."""
    qs = sorted(series.items())
    if not qs: return "unknown_discontinuity", None, {}
    seg = {}
    first_pos = next((i for i, (_, r) in enumerate(qs) if r["revenue_value"] > 0), None)
    gaps = sum(1 for (a, b) in zip(qs, qs[1:])
               if (b[0][0] - a[0][0]) * 4 + (b[0][1] - a[0][1]) > 1)
    if first_pos is not None and first_pos >= 4:
        status, start = "spac_successor", qs[first_pos][0]
        for i, (k, _) in enumerate(qs): seg[k] = 2 if i >= first_pos else 1
    elif gaps >= 2:
        status, start = "unknown_discontinuity", qs[-1][0]
        seg = {k: 1 for k, _ in qs}
    else:
        status, start = "continuous", qs[0][0]
        seg = {k: 1 for k, _ in qs}
    return status, start, seg

def counts(series, seg, start):
    op_seg = seg.get(start, 1) if start else 1
    op = [r for k, r in series.items() if seg.get(k, 1) == op_seg]
    reported = len(op)
    positive = sum(1 for r in op if r["revenue_value"] > 0)
    return reported, positive
