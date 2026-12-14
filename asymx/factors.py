"""Step 2 — typed factor-input contract.

Fixes applied:
- Fix 2: `asof` filter prevents future quarters from leaking into past queries.
  Limitation: a quarter restated after `asof` drops out entirely (no original
  value shown). Full as-of rebuilding is Phase 4 scope.
- Fix 3: TTM requires back-to-back quarters (gap 0–7 days); else returns None.
- Fix 6: TTM and market_cap carry accession and filed_at for provenance.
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


def _quarter_points(dsn, cik, asof):
    with store.conn(dsn) as c:
        rows = c.execute("""SELECT revenue, period_start, period_end, accession, filed, source
                            FROM quarterly_revenue WHERE cik=%s AND fiscal_quarter IS NOT NULL
                              AND filed <= %s
                            ORDER BY period_end DESC""", (cik, asof)).fetchall()
    return [FactorPoint(value=Decimal(str(r["revenue"])), unit="USD",
                        period_end=str(r["period_end"]), period_start=str(r["period_start"]),
                        accession=r["accession"],
                        filed_at=str(r["filed"]) if r["filed"] else None,
                        source=r["source"] or "reported") for r in rows]


def latest_quarter(dsn, cik, asof):
    pts = _quarter_points(dsn, cik, asof)
    if not pts:
        return None
    p = pts[0]
    return FactorPoint(**{**p.__dict__, "as_of": asof, "tag": "revenue_quarter"})


def ttm_revenue(dsn, cik, asof):
    return _ttm_from_quarters(_quarter_points(dsn, cik, asof), asof)


def _ttm_from_quarters(qs, asof):
    qs = sorted(qs, key=lambda q: q.period_end, reverse=True)[:4]
    if len(qs) < 4:
        return None
    # Back-to-back check (fix 3): quarters must be consecutive
    for newer, older in zip(qs, qs[1:]):
        gap = (date.fromisoformat(newer.period_start) - date.fromisoformat(older.period_end)).days
        if not 0 < gap <= 7:
            return None
    return FactorPoint(value=sum(q.value for q in qs), unit=qs[0].unit,
                       period_end=qs[0].period_end, period_start=qs[-1].period_start, as_of=asof,
                       accession=",".join(sorted({q.accession for q in qs if q.accession})) or None,
                       filed_at=max((q.filed_at for q in qs if q.filed_at), default=None),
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
                       tag="market_cap", source="price_x_shares",
                       accession=shares_point.accession, filed_at=shares_point.filed_at)


def factor_bundle(dsn, cik, asof):
    return dict(cik=cik, as_of=asof,
                revenue_quarter=latest_quarter(dsn, cik, asof),
                revenue_ttm=ttm_revenue(dsn, cik, asof),
                shares=latest_shares(dsn, cik, asof),
                market_cap=market_cap(dsn, cik, asof))
