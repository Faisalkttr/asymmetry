"""Fiscal-quarter construction keyed by ACTUAL period dates.

SEC companyfacts fy/fp describe the FILING's period focus, not each fact's period:
a Q1 10-Q carries the current quarter AND the prior-year comparative under the same
(fy, fp). Grouping by (fy, fp) collides two periods and, first-wins, substitutes last
year's numbers. We group by (period_start, period_end), derive fiscal labels from the
containing annual period, and derive missing quarters only within one fiscal year.
"""
from datetime import date, timedelta

REV_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
DUR = ((75, 105, "quarter"), (165, 200, "half"), (255, 295, "ninemo"), (350, 380, "annual"))


def _pd(s):
    y, m, d = map(int, str(s)[:10].split("-"))
    return date(y, m, d)


def _cls(days):
    for lo, hi, name in DUR:
        if lo <= days <= hi:
            return name
    return None


def _obs(cf):
    best = {}
    for ns, tags in (cf.get("facts") or {}).items():
        for tag in REV_TAGS:
            for unit, entries in ((tags.get(tag) or {}).get("units") or {}).items():
                for e in entries:
                    if e.get("dim") or "start" not in e or "end" not in e or "filed" not in e:
                        continue
                    try:
                        days = (_pd(e["end"]) - _pd(e["start"])).days + 1
                    except Exception:
                        continue
                    c = _cls(days)
                    if not c:
                        continue
                    k = (tag, e["start"], e["end"])
                    cur = best.get(k)
                    if cur is None or (e["filed"], e.get("accn") or "") > (cur["filed"], cur.get("accn") or ""):
                        best[k] = dict(tag=tag, unit=unit, start=e["start"], end=e["end"],
                                       cls=c, val=float(e["val"]), accn=e.get("accn"),
                                       filed=e["filed"], form=e.get("form"))
    return list(best.values())


def _derive(total, prior, label):
    return dict(value=total["val"] - prior["val"],
                start=(_pd(prior["end"]) + timedelta(days=1)).isoformat(),
                end=total["end"], source=f"derived_{label}",
                accn=total.get("accn"), filed=total.get("filed"))


def quarterly_series(cf):
    obs = _obs(cf)
    if not obs:
        return []
    qc = {}
    for o in obs:
        if o["cls"] == "quarter":
            qc[o["tag"]] = qc.get(o["tag"], 0) + 1
    primary = max(qc, key=qc.get) if qc else REV_TAGS[0]
    per = {}
    for o in sorted(obs, key=lambda o: 0 if o["tag"] == primary else 1):
        per.setdefault((o["start"], o["end"]), o)

    annuals = sorted([o for o in per.values() if o["cls"] == "annual"], key=lambda o: o["start"])
    out, used = [], set()
    for A in annuals:
        fy = _pd(A["end"]).year
        inside = sorted([o for o in per.values()
                         if o["cls"] == "quarter" and A["start"] <= o["start"]
                         and o["end"] <= A["end"] and (o["start"], o["end"]) not in used],
                        key=lambda o: o["start"])
        h1 = next((o for o in per.values() if o["cls"] == "half"
                   and o["start"] == A["start"] and o["end"] <= A["end"]), None)
        n9 = next((o for o in per.values() if o["cls"] == "ninemo"
                   and o["start"] == A["start"] and o["end"] <= A["end"]), None)
        slots = {}
        for i, q in enumerate(inside[:4]):
            slots[i + 1] = dict(value=q["val"], start=q["start"], end=q["end"],
                                source="reported", accn=q["accn"], filed=q["filed"])
            used.add((q["start"], q["end"]))
        if 2 not in slots and slots.get(1) and h1:
            slots[2] = _derive(h1, slots[1], "Q2")
        if 3 not in slots and h1 and n9:
            slots[3] = _derive(n9, h1, "Q3")
        if 4 not in slots and n9:
            slots[4] = _derive(A, n9, "Q4")
        for n in sorted(slots):
            s = slots[n]
            out.append(dict(fiscal_year=fy, fiscal_quarter=f"Q{n}", value=s["value"],
                            period_start=s["start"], period_end=s["end"], source=s["source"],
                            accession=s.get("accn"), filed=s.get("filed"), tag=primary))
    for o in sorted(per.values(), key=lambda o: o["start"]):
        if o["cls"] == "quarter" and (o["start"], o["end"]) not in used:
            out.append(dict(fiscal_year=_pd(o["end"]).year, fiscal_quarter=None,
                            value=o["val"], period_start=o["start"], period_end=o["end"],
                            source="reported_orphan", accession=o["accn"],
                            filed=o["filed"], tag=o["tag"]))
    out.sort(key=lambda r: (r["period_start"], r["period_end"]))
    return out


def continuity(series):
    qs = [r for r in series if r.get("value") is not None]
    if not qs:
        return ("no_history", None, 1)
    lz = 0
    for r in qs:
        if r["value"] == 0:
            lz += 1
        else:
            break
    status, start = "continuous", None
    if lz >= 4:
        nz = next((r for r in qs if r["value"] > 0), None)
        status = "spac_successor"
        start = nz["period_start"] if nz else None
    for a, b in zip(qs, qs[1:]):
        if (_pd(b["period_start"]) - _pd(a["period_end"])).days > 100:
            status = "unknown_discontinuity"
            break
    return (status, start, 1)


def counts(series, seg, start):
    rows = [r for r in series if not start or r["period_start"] >= start]
    reported = len(rows)
    positive = sum(1 for r in rows if (r["value"] or 0) > 0)
    return reported, positive