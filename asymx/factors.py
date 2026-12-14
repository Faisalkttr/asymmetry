"""Step 2 — typed factor-input contract. The stable surface Phase 2 engines consume.

Every factor is typed (Decimal + unit), provenance-bearing (accession + filed_at),
and read from stored data only (quarterly_revenue, facts_raw via asymx.pit, prices).
Zero credits, zero SEC calls.

Scope note: quarterly factors read quarterly_revenue, which is CURRENT-STATE (derived
Q4 included). As-of-reconstructed derived quarters for backtesting are Phase 4 scope.
Share counts and market cap are point-in-time as of `asof`.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from asymx import store, pit

SHARE_TAGS = ("CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding")
SHARE_UNITS = ("shares", "share")


@dataclass(frozen=True)
class FactorPoint:
    value: Decimal
    unit: str
    period_end: str
    period_start: Optional[str] = None
    as_of: Optional[str] = None
    tag: Optional[str] = None
    accession: Optional[str] = None
    filed_at: Optional[str] = None
    source: Optional[str] = None
    confidence: str = "high"


def _quarter_points(dsn, cik):
    with store.conn(dsn) as c:
        rows = c.execute("""SELECT revenue, period_start, period_end, accession, filed, source
                            FROM quarterly_revenue WHERE cik=%s AND fiscal_quarter IS NOT NULL
                            ORDER BY period_end DESC""", (cik,)).fetchall()
    return [FactorPoint(value=Decimal(str(r["revenue"])), unit="USD",
                        period_end=str(r["period_end"]), period_start=str(r["period_start"]),
                        accession=r["accession"],
                        filed_at=str(r["filed"]) if r["filed"] else None,
                        source=r["source"] or "reported") for r in rows]


def latest_quarter(dsn, cik, asof):
    pts = _quarter_points(dsn, cik)
    if not pts:
        return None
    p = pts[0]
    return FactorPoint(**{**p.__dict__, "as_of": asof, "tag": "revenue_quarter"})


def ttm_revenue(dsn, cik, asof):
    return _ttm_from_quarters(_quarter_points(dsn, cik), asof)


def _ttm_from_quarters(qs, asof):
    qs = sorted(qs, key=lambda q: q.period_end, reverse=True)[:4]
    if len(qs) < 4:
        return None
    return FactorPoint(value=sum(q.value for q in qs), unit=qs[0].unit,
                       period_end=qs[0].period_end, as_of=asof,
                       tag="revenue_ttm", source="sum_of_4_quarters")


def latest_shares(dsn, cik, asof):
    sel, _ = pit.facts_asof(dsn, cik, asof)
    cands = [o for o in sel.values() if o.get("tag") in SHARE_TAGS]
    pref = [o for o in cands if str(o.get("unit")).lower() in SHARE_UNITS]
    pool = pref or cands
    if not pool:
        return None
    o = max(pool, key=lambda x: str(x["period_end"]))
    return FactorPoint(value=o["value"], unit=str(o.get("unit")),
                       period_end=str(o["period_end"]), as_of=asof,
                       tag="shares", accession=o.get("accession"),
                       filed_at=str(o["filed_at"]) if o.get("filed_at") else None)


def market_cap(dsn, cik, asof):
    sh = latest_shares(dsn, cik, asof)
    if not sh:
        return None
    with store.conn(dsn) as c:
        r = c.execute("""SELECT close FROM prices WHERE cik=%s AND trade_date<=%s
                         ORDER BY trade_date DESC LIMIT 1""", (cik, asof)).fetchone()
    if not r or r["close"] is None:
        return None
    return _cap(Decimal(str(r["close"])), sh, asof)


def _cap(price, shares_point, asof=None):
    return FactorPoint(value=price * shares_point.value, unit="USD",
                       period_end=shares_point.period_end, as_of=asof,
                       tag="market_cap", source="price_x_shares")


def factor_bundle(dsn, cik, asof):
    return dict(cik=cik, as_of=asof,
                revenue_quarter=latest_quarter(dsn, cik, asof),
                revenue_ttm=ttm_revenue(dsn, cik, asof),
                shares=latest_shares(dsn, cik, asof),
                market_cap=market_cap(dsn, cik, asof))
