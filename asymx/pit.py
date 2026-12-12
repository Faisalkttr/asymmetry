"""Immutable point-in-time fact selection.

Economic identity: (taxonomy, tag, unit, period_start, period_end, dimension_key)
Selection: latest filed_at, then accession, then raw_fact_id. Values are Decimal.

Continuity detection uses DURATION CLASSES, not start-date sharing. The earlier
shared-anchor rule false-flagged the earliest annual period of every company and
every non-calendar fiscal year.
"""
from datetime import date
from decimal import Decimal

ECONOMIC_KEY = ("taxonomy", "tag", "unit", "period_start", "period_end", "dimension_key")

INSTANT_TAGS = frozenset({
    "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "LongTermDebtCurrent",
    "DebtCurrent", "OperatingLeaseLiability", "AccountsReceivableNetCurrent", "InventoryNet",
    "AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquity",
    "CommonStockSharesOutstanding", "ContractWithCustomerLiabilityCurrent",
    "ContractWithCustomerLiabilityNoncurrent", "RevenueRemainingPerformanceObligation",
})

QUARTER = (75, 105)
DUR_CLASSES = (QUARTER, (165, 200), (255, 295), (350, 380))


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _s(v):
    return "" if v is None else str(v)


def _d(s):
    y, m, dd = map(int, _s(s)[:10].split("-"))
    return date(y, m, dd)


def _days(o):
    return (_d(o["period_end"]) - _d(o["period_start"])).days + 1


def _cls(days):
    for c in DUR_CLASSES:
        if c[0] <= days <= c[1]:
            return c
    return None


def economic_key(obs):
    return tuple(_s(obs.get(k)) for k in ECONOMIC_KEY)


def _rank(o):
    return (_s(o.get("filed_at")), _s(o.get("accession")), int(o.get("raw_fact_id") or 0))


def select_asof(observations, asof):
    asof_s = _s(asof)
    candidates, excluded = {}, []
    for o in observations:
        if not o.get("filed_at") or _s(o["filed_at"]) > asof_s:
            continue
        if o.get("tag") not in INSTANT_TAGS and not o.get("period_start"):
            excluded.append(dict(reason="DURATION_WITHOUT_START",
                                 raw_fact_id=o.get("raw_fact_id"), tag=o.get("tag"),
                                 accession=o.get("accession")))
            continue
        candidates.setdefault(economic_key(o), []).append(o)
    selected, audit = {}, {}
    for k, group in candidates.items():
        winner = sorted(group, key=_rank)[-1]
        selected[k] = winner
        audit[k] = dict(candidates=len(group), superseded=len(group) - 1,
                        chosen_accession=winner.get("accession"),
                        chosen_filed_at=_s(winner.get("filed_at")),
                        chosen_raw_fact_id=winner.get("raw_fact_id"))
    return selected, dict(keys=audit, excluded=excluded,
                          available_observations=sum(len(g) for g in candidates.values()))


def facts_asof(dsn, cik, asof):
    from asymx import store
    with store.conn(dsn) as c:
        rows = c.execute("""
            SELECT raw_fact_id, cik, source_kind, accession, taxonomy, tag, unit,
                   period_start, period_end, fy, fp, form, frame, dimension_key,
                   decimals, value, filed_at
            FROM facts_raw
            WHERE cik = %s AND filed_at IS NOT NULL AND filed_at <= %s
            ORDER BY raw_fact_id""", (str(cik), asof)).fetchall()
    obs = [dict(r) for r in rows]
    for o in obs:
        o["value"] = _dec(o["value"])
    return select_asof(obs, asof)


def _concept(selected, tag, unit, dimension_key):
    return [o for o in selected.values()
            if o.get("tag") == tag and _s(o.get("unit")) == unit
            and _s(o.get("dimension_key")) == dimension_key]


def period_anomalies(selected, tag, unit="USD", dimension_key=""):
    """Two rules, both duration-based:
      1. NON_STANDARD_DURATION — length fits no fiscal class (e.g. 5d, 40d stubs).
      2. SUCCESSOR_STUB_SUSPECTED — shares period_end with a longer period but is not
         a standalone quarter (e.g. BTU 2016-04-13..2016-12-31, 263d).
    Normal annual, 53-week, and non-calendar fiscal years are NOT flagged."""
    obs = [o for o in _concept(selected, tag, unit, dimension_key) if o.get("period_start")]
    by_end = {}
    for o in obs:
        by_end.setdefault(_s(o["period_end"]), []).append(o)
    out = []
    for o in obs:
        days = _days(o)
        c = _cls(days)
        reason = None
        if c is None:
            reason = "NON_STANDARD_DURATION"
        elif c != QUARTER:
            for p in by_end[_s(o["period_end"])]:
                if _s(p["period_start"]) < _s(o["period_start"]):
                    reason = "SUCCESSOR_STUB_SUSPECTED"
                    break
        if reason:
            out.append(dict(reason=reason, tag=tag, period_start=_s(o["period_start"]),
                            period_end=_s(o["period_end"]), duration_days=days,
                            accession=o.get("accession"), raw_fact_id=o.get("raw_fact_id")))
    return out


def series(selected, tag, unit="USD", dimension_key=""):
    obs = [o for o in _concept(selected, tag, unit, dimension_key) if o.get("period_start")]
    rows = sorted(obs, key=lambda o: (_s(o["period_start"]), _s(o["period_end"])))
    return rows, period_anomalies(selected, tag, unit, dimension_key)


def latest_instant(selected, tag, unit="USD", dimension_key=""):
    obs = _concept(selected, tag, unit, dimension_key)
    return max(obs, key=lambda o: _s(o["period_end"])) if obs else None


def filter_continuity(selected, seg_by_fy_fp):
    if not seg_by_fy_fp:
        return selected
    return {k: o for k, o in selected.items()
            if (o.get("fy"), o.get("fp")) in seg_by_fy_fp}