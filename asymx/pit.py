"""Immutable point-in-time fact selection. Pure selection, Decimal values.
Continuity via duration classes; (fy, fp) is NOT sufficient for fresh-start entities.

Form precedence (17 Dec 2026): for the same economic key, a periodic report
(10-K/10-Q family) outranks an 8-K, which outranks everything else — including
DEF 14A proxies, whose pay-versus-performance tables re-tag NetIncomeLoss,
sometimes at a different scale. A later proxy must never displace an earlier
10-K. Within a tier, latest filing wins; amendments outrank originals in-tier.
"""
from datetime import date
from decimal import Decimal

ECONOMIC_KEY = ("taxonomy", "tag", "unit", "period_start", "period_end", "dimension_key")

INSTANT_TAGS = frozenset({
    # original
    "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "LongTermDebtCurrent",
    "DebtCurrent", "OperatingLeaseLiability", "AccountsReceivableNetCurrent", "InventoryNet",
    "AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquity",
    "CommonStockSharesOutstanding",
    "EntityCommonStockSharesOutstanding",   # dei cover page — no period_start by design
    "ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent",
    "RevenueRemainingPerformanceObligation",
    # quality instants (added 17 Dec)
    "Assets", "AccountsPayableCurrent", "PropertyPlantAndEquipmentNet",
    # survival instants (added 17 Dec)
    "ShortTermInvestments", "MarketableSecuritiesCurrent",
    "RestrictedCashAndCashEquivalentsAtCarryingValue",
    "ShortTermBorrowings", "LongTermDebt", "ConvertibleDebt", "ConvertibleNotesPayable",
    "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent",
    "RestrictedCashCurrent", "RestrictedCashNoncurrent",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
})

QUARTER = (75, 120)
DUR_CLASSES = (QUARTER, (165, 210), (245, 295), (350, 380))

from asymx.forms import TIER1_FORMS, TIER2_FORMS, form_tier  # single source of truth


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
    """Latest filing, then accession, then VALUE (same tie-break as survival_rules.FactSet),
    then raw_fact_id. Selection is therefore independent of input order even when
    raw_fact_id is absent, and agrees with FactSet when it is present."""
    v = o.get("value")
    return (_s(o.get("filed_at")), _s(o.get("accession")),
            "" if v is None else str(_dec(v)), int(o.get("raw_fact_id") or 0))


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
        tmin = min(form_tier(o) for o in group)
        pool = [o for o in group if form_tier(o) == tmin]
        winner = max(pool, key=_rank)
        selected[k] = winner
        audit[k] = dict(candidates=len(group), superseded=len(group) - 1,
                        chosen_accession=winner.get("accession"),
                        chosen_filed_at=_s(winner.get("filed_at")),
                        chosen_raw_fact_id=winner.get("raw_fact_id"),
                        chosen_form=_s(winner.get("form")), chosen_tier=tmin,
                        tiers_present=sorted({form_tier(o) for o in group}))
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


def merge_observations(cands):
    """Latest-filed observation per (period_start, period_end).
    Used to reconcile quarterly_revenue (derived, possibly stale) with raw PIT
    observations (possibly amended). On equal filing dates the raw observation wins,
    because the table is derived from it. Returns one row per period.
    """
    by_period = {}
    for r in cands:
        k = (_s(r.get("period_start")), _s(r.get("period_end")))
        key = (_s(r.get("filed_at")), 1 if r.get("raw_fact_id") else 0)
        cur = by_period.get(k)
        if cur is None or key > (_s(cur.get("filed_at")), 1 if cur.get("raw_fact_id") else 0):
            by_period[k] = r
    return list(by_period.values())
