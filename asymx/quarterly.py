"""Fiscal-quarter construction keyed by ACTUAL period dates.

Duration classes allow for 12/13/16/17-week quarters and 52/53-week years.
Frames come from the YTD ladder sharing one period_start. A reported quarter that
chains from the previous slot is accepted without a YTD anchor, and a missing
intermediate anchor is replaced by the sum of the preceding quarters
(Q4 = annual - Q1 - Q2 - Q3 when there is no 9M). Fiscal-year labels:
- with an annual anchor: year of the annual period_end
- in-progress (no annual yet): year of Q1 end, +1 when Q1 ends after the company's
  established fiscal-year-end month (non-calendar and 52/53-week fiscal years)
A q1-only frame is accepted only when Q1 starts in the fiscal-year-start month, so a
lone mid-year quarter stays an orphan instead of becoming a fake Q1, while a new
year's Q1 is written as soon as its 10-Q lands.
"""
from collections import Counter
from datetime import date, timedelta

REV_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
DUR = ((75, 120, "quarter"), (165, 210, "half"), (245, 295, "ninemo"), (350, 380, "annual"))
GAP_FLAG_DAYS = 35          # contiguous quarters gap 1 day; ONE missing quarter ~90
RECENT_WINDOW = 12          # status looks only at the last 12 quarters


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


def _fy_end_month(allp):
    months = Counter(_pd(o["end"]).month for o in allp if o["cls"] == "annual")
    return months.most_common(1)[0][0] if months else 12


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
    fym = _fy_end_month(allp)
    fy_start_month = (fym % 12) + 1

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
        if not q1:
            continue
        if not any(anchors[n] for n in (2, 3, 4)) and _pd(q1["start"]).month != fy_start_month:
            continue                      # lone mid-year quarter -> orphan below
        fy = (_pd(ann["end"]).year if ann else
              _pd(q1["end"]).year + (1 if _pd(q1["end"]).month > fym else 0))
        slots = {1: _slot(q1, "reported")}
        consumed.add((q1["start"], q1["end"]))
        for n in (2, 3, 4):
            anchor, prevA, prev = anchors[n], anchors[n - 1], slots.get(n - 1)
            rep = None
            if prev:
                want = (_pd(prev["end"]) + timedelta(days=1)).isoformat()
                rep = next((o for o in allp
                            if o["cls"] == "quarter" and o["start"] == want
                            and (anchor is None or o["end"] == anchor["end"])
                            and (o["start"], o["end"]) not in consumed), None)
            if rep:
                slots[n] = _slot(rep, "reported")
                consumed.add((rep["start"], rep["end"]))
                continue
            if not anchor or not prev or _pd(anchor["end"]) <= _pd(prev["end"]):
                continue
            if prevA:
                base = prevA["val"]
            elif all(k in slots for k in range(1, n)):
                base = sum(slots[k]["value"] for k in range(1, n))
            else:
                continue
            slots[n] = dict(value=anchor["val"] - base,
                            start=(_pd(prev["end"]) + timedelta(days=1)).isoformat(),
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
    recent = qs[-RECENT_WINDOW:]          # ancient holes no longer condemn the company
    for a, b in zip(recent, recent[1:]):
        if (_pd(b["period_start"]) - _pd(a["period_end"])).days > GAP_FLAG_DAYS:
            status = "unknown_discontinuity"
            break
    return (status, start, 1)


def counts(series, seg, start):
    rows = [r for r in series if not start or r["period_start"] >= start]
    reported = len(rows)
    positive = sum(1 for r in rows if (r["value"] or 0) > 0)
    return reported, positive