"""Immutable point-in-time fact selection.

Selection is a PURE function over observations, so it is unit-testable without a
database and cannot drift from the SQL that fetches them. The database performs
availability filtering only (filed_at <= asof); all ordering rules live here.

Identity of an economic fact:
    (taxonomy, tag, unit, period_start, period_end, dimension_key)

Selection among available observations:
    latest filed_at, then accession, then raw_fact_id.

Values are Decimal for exact reproducibility. Continuity segment is NOT part of
identity — it is an analyst-level filter applied after selection.
"""
from decimal import Decimal

ECONOMIC_KEY = ("taxonomy", "tag", "unit", "period_start", "period_end", "dimension_key")

# Concepts that describe a span. A span without a start is unusable for duration math.
INSTANT_TAGS = frozenset({
    "CashAndCashEquivalentsAtCarryingValue", "LongTermDebtNoncurrent", "LongTermDebtCurrent",
    "DebtCurrent", "OperatingLeaseLiability", "AccountsReceivableNetCurrent", "InventoryNet",
    "AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquity",
    "CommonStockSharesOutstanding", "ContractWithCustomerLiabilityCurrent",
    "ContractWithCustomerLiabilityNoncurrent", "RevenueRemainingPerformanceObligation",
})


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _s(v):
    return "" if v is None else str(v)


def economic_key(obs):
    return tuple(_s(obs.get(k)) for k in ECONOMIC_KEY)


def _rank(o):
    return (_s(o.get("filed_at")), _s(o.get("accession")), int(o.get("raw_fact_id") or 0))


def select_asof(observations, asof):
    """Pure. Returns (selected, audit).

    selected: {economic_key_tuple: observation}
    audit:    per-key candidate/superseded counts, plus exclusions.
    """
    asof_s = _s(asof)
    candidates, excluded = {}, []
    for o in observations:
        if not o.get("filed_at") or _s(o["filed_at"]) > asof_s:
            continue                                   # not public at asof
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
    """Database-backed PIT read. Returns (selected, audit)."""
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


def series(selected, tag, unit="USD", dimension_key=""):
    """Duration observations for one concept, ordered by period. Instant facts excluded."""
    out = [o for k, o in selected.items()
           if o.get("tag") == tag and _s(o.get("unit")) == unit
           and _s(o.get("dimension_key")) == dimension_key and o.get("period_start")]
    return sorted(out, key=lambda o: (_s(o["period_start"]), _s(o["period_end"])))


def latest_instant(selected, tag, unit="USD", dimension_key=""):
    out = [o for k, o in selected.items()
           if o.get("tag") == tag and _s(o.get("unit")) == unit
           and _s(o.get("dimension_key")) == dimension_key]
    return max(out, key=lambda o: _s(o["period_end"])) if out else None


def filter_continuity(selected, seg_by_fy_fp):
    """Analyst-level filter. seg_by_fy_fp: {(fy, fp): segment_id} from quarterly.continuity.
    Observations whose (fy, fp) is absent from the map are dropped, not defaulted."""
    if not seg_by_fy_fp:
        return selected
    return {k: o for k, o in selected.items()
            if (o.get("fy"), o.get("fp")) in seg_by_fy_fp}