"""Fiscal-quarter construction keyed by ACTUAL period dates.

SEC companyfacts fy/fp describe the FILING's period focus, not each fact's period:
a Q1 10-Q carries the current quarter AND the prior-year comparative under the same
(fy, fp). Grouping by (fy, fp) collides two periods and, first-wins, substitutes last
year's numbers. We group by (period_start, period_end) and build fiscal-year frames
from the YTD ladder (Q1 / H1 / 9M / FY sharing one start), so the current in-progress
year works before its 10-K exists.

Periods whose duration fits no fiscal class (e.g. 5-day predecessor stubs) are NOT
quarters and are excluded here; asymx.pit.period_anomalies surfaces them separately.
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


def _slot(o, source):
    return dict(value=o["val"], start=o["start"], end=o["end"], source=source,
                accn=o.get("accn"), filed=o.get("filed"))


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
    allp = list(per.values())

    by_start = {}
    for o in allp:
        by_start.setdefault(o["start"], []).append(o)

    out, consumed = [], set()
    for S in sorted(by_start):
        g = by_start[S]
        q1 = next((o for o in g if o["cls"] == "quarter"), None)
        half = next((o for o in g if o["cls"] == "half"), None)
        n9 = next((o for o in g if o["cls"] == "ninemo"), None)
        ann = next((o for o in g if o["cls"] == "annual"), None)
        anchors = {1: q1, 2: half, 3: n9, 4: ann}
        if not q1 or not any(anchors[n] for n in (2, 3, 4)):
            continue                      # lone quarter: ordinal unknown -> orphan below
        ends = [o["end"] for o in anchors.values() if o]
        fy = _pd(ann["end"]).year if ann else _pd(max(ends)).year
        slots = {1: _slot(q1, "reported")}
        consumed.add((q1["start"], q1["end"]))
        for n in (2, 3, 4):
            anchor, prevA = anchors[n], anchors[n - 1]
            if not anchor:
                continue
            rep = None
            if slots.get(n - 1):
                want = (_pd(slots[n - 1]["end"]) + timedelta(days=1)).isoformat()
                rep = next((o for o in allp
                            if o["cls"] == "quarter" and o["start"] == want
                            and o["end"] == anchor["end"]
                            and (o["start"], o["end"]) not in consumed), None)
            if rep:
                slots[n] = _slot(rep, "reported")
                consumed.add((rep["start"], rep["end"]))
            elif prevA and _pd(anchor["end"]) > _pd(prevA["end"]):
                slots[n] = dict(value=anchor["val"] - prevA["val"],
                                start=(_pd(prevA["end"]) + timedelta(days=1)).isoformat(),
                                end=anchor["end"], source=f"derived_Q{n}",
                                accn=anchor.get("accn"), filed=anchor.get("filed"))
        for n in sorted(slots):
            s = slots[n]
            out.append(dict(fiscal_year=fy, fiscal_quarter=f"Q{n}", value=s["value"],
                            period_start=s["start"], period_end=s["end"], source=s["source"],
                            accession=s.get("accn"), filed=s.get("filed"), tag=primary))

    for o in sorted(allp, key=lambda o: o["start"]):
        if o["cls"] == "quarter" and (o["start"], o["end"]) not in consumed:
            consumed.add((o["start"], o["end"]))
            out.append(dict(fiscal_year=_pd(o["end"]).year, fiscal_quarter=None,
                            value=o["val"], period_start=o["start"], period_end=o["end"],
                            source="reported_orphan", accession=o.get("accn"),
                            filed=o.get("filed"), tag=o["tag"]))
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