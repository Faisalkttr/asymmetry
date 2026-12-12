"""Immutable point-in-time fact selection.

Selection is a PURE function over observations, unit-testable without a database.
The database performs availability filtering only (filed_at <= asof); all ordering
rules live here.

Economic identity: (taxonomy, tag, unit, period_start, period_end, dimension_key)
Selection: latest filed_at, then accession, then raw_fact_id.
Values are Decimal for exact reproducibility.

CONTINUITY: (fy, fp) is NOT sufficient to separate reporting entities. Fresh-start
accounting (e.g. post-Chapter-11 successor periods) can share fy/fp with predecessor
periods. We therefore DETECT non-standard periods and refuse to build a clean series
rather than silently blending entities. Correct segmentation requires filing text.
"""
from collections import Counter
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

QUARTER_DAYS = (75, 105)


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _s(v):
    return "" if v is None else str(v)


def _d(s):
    y, m, dd = map(int, _s(s)[:10].split("-"))
    return date(y, m, dd)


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
        ordered = sorted(group, key=_rank)
        winner = ordered[-1]
        selected[k] = winner
        audit[k] = dict(candidates=len(group), superseded=len(group) - 1,
                        chosen_accession=winner.get("accession"),
                        chosen_filed_at=_s(winner.get("filed_at")),
                        chosen_raw_fact_id=winner.get("raw_fact_id"))
    return selected, dict(keys=audit, excluded=excluded,
                          available_observations=sum(len(g) for g in candidates.values()))


def facts_asof(dsn, cik, asof):
    from asymx import store
    with store.conn(S_neon(dsn)) as c:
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


def S_neon(dsn):
    return dsn


def _concept(selected, tag, unit, dimension_key):
    return [o for o in selected.values()
            if o.get("tag") == tag and _s(o.get("unit")) == unit
            and _s(o.get("dimension_key")) == dimension_key]


def period_anomalies(selected, tag, unit="USD", dimension_key=""):
    """Flag durations whose start is neither a shared fiscal anchor nor a standalone
    quarter. Catches fresh-start successor stubs without false-positiving on 52/53-week
    retail calendars (whose anchors are shared across Q1/H1/9M/FY)."""
    obs = [o for o in _concept(selected, tag, unit, dimension_key) if o.get("period_start")]
    starts = Counter(_s(o["period_start"]) for o in obs)
    out = []
    for o in obs:
        days = (_d(o["period_end"]) - _d(o["period_start"])).days + 1
        is_quarter = QUARTER_DAYS[0] <= days <= QUARTER_DAYS[1]
        shared_anchor = starts[_s(o["period_start"])] > 1
        if not is_quarter and not shared_anchor:
            out.append(dict(reason="NON_STANDARD_PERIOD_START", tag=tag,
                            period_start=_s(o["period_start"]), period_end=_s(o["period_end"]),
                            duration_days=days, accession=o.get("accession"),
                            raw_fact_id=o.get("raw_fact_id")))
    return out


def series(selected, tag, unit="USD", dimension_key=""):
    """Duration observations ordered by period. Returns (rows, issues).
    Callers MUST inspect issues; a non-empty list means the series may span
    reporting entities and must not be used for trend math without adjudication."""
    obs = [o for o in _concept(selected, tag, unit, dimension_key) if o.get("period_start")]
    rows = sorted(obs, key=lambda o: (_s(o["period_start"]), _s(o["period_end"])))
    return rows, period_anomalies(selected, tag, unit, dimension_key)


def latest_instant(selected, tag, unit="USD", dimension_key=""):
    obs = _concept(selected, tag, unit, dimension_key)
    return max(obs, key=lambda o: _s(o["period_end"])) if obs else None


def filter_continuity(selected, seg_by_fy_fp):
    """(fy, fp) filter. INSUFFICIENT for fresh-start entities — always combine with
    period_anomalies(). Kept for SPAC-successor segmentation where it is adequate."""
    if not seg_by_fy_fp:
        return selected
    return {k: o for k, o in selected.items()
            if (o.get("fy"), o.get("fp")) in seg_by_fy_fp}