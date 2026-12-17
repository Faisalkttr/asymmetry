"""Comparison scope must equal selection scope (18 Dec 2026).
Proven case: HPK 95,069,000 (10-K) vs 95,069,000,000 (DEF 14A 0001437749-26-014193).
A proxy the engine can never select must not block a calculation.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import quality_rules as Q
from asymx.engines import basis as B
from asymx.engines.survival_rules import FactSet

ASOF = "2026-12-17"
NI, OCF, ASSETS = Q.NI, Q.OCF, Q.ASSETS


def row(tag, v, start, end, filed, acc, form="10-Q", cik="1792849"):
    return dict(cik=cik, taxonomy="us-gaap", tag=tag, unit="USD", value=v,
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form=form)


def inst(tag, v, end, filed, acc, form="10-K", cik="1792849"):
    return row(tag, v, None, end, filed, acc, form, cik)


def hpk_clean():
    rows = []
    for tag, v in ((NI, 18_963_000), (OCF, 511_597_000), (Q.REV_TAGS[0], 1_000e6),
                   (Q.CAPEX, 200e6), (Q.SBC, 5e6), (Q.EBIT, 300e6)):
        rows += [row(tag, v, "2025-01-01", "2025-12-31", "2026-03-11", "K1", "10-K"),
                 row(tag, v * .75, "2026-01-01", "2026-09-30", "2026-11-09", "Q3", "10-Q"),
                 row(tag, v * .75, "2025-01-01", "2025-09-30", "2025-11-05", "Q3P", "10-Q")]
    rows += [inst(ASSETS, 3_213_714_000, "2025-12-31", "2026-03-11", "K1"),
             inst(ASSETS, 3_063_288_000, "2024-12-31", "2025-03-10", "K0")]
    return rows


def run(rows, asof=ASOF, verifications=None):
    reg = B.scan(rows, asof, verifications=verifications)
    return Q.evaluate_tier1(FactSet(rows, asof), "HPK", basis=reg), reg


def test_proxy_only_discontinuity_does_not_block():
    rows = hpk_clean() + [
        row(NI, 18_963_000_000, "2025-01-01", "2025-12-31", "2026-04-30",
            "0001437749-26-014193", "DEF 14A"),
        row(NI, 95_069_000_000, "2024-01-01", "2024-12-31", "2026-04-30",
            "0001437749-26-014193", "DEF 14A")]
    out, reg = run(rows)
    assert len(reg) == 0, [e.to_dict() for e in reg.entries()]
    assert out["accruals"]["state"] in ("AVAILABLE", "PARTIAL")
    assert B.REASON_TTM not in out["accruals"]["reasons"]
    assert out["cfo_conversion"]["state"] != "UNKNOWN"


def test_tier1_restatement_still_blocks():
    rows = hpk_clean() + [row(NI, -29_531_000, "2025-01-01", "2025-09-30",
                            "2026-11-13", "NEW", "10-Q")]
    out, reg = run(rows)
    e = [x for x in reg.entries() if x.tag == NI][0]
    assert e.compared_tier == 1 and set(e.forms) == {"10-Q"}
    assert out["cfo_conversion"]["state"] == "UNKNOWN"
    assert B.REASON_TTM in out["cfo_conversion"]["reasons"]


def test_8k_only_source_is_compared_within_tier2():
    rows = [row(NI, 1_000_000, "2025-01-01", "2025-09-30", "2025-11-01", "E1", "8-K"),
            row(NI, 9_000_000, "2025-01-01", "2025-09-30", "2026-02-01", "E2", "8-K")]
    _, reg = run(rows)
    e = [x for x in reg.entries() if x.tag == NI][0]
    assert e.compared_tier == 2


def test_10k_amendment_within_tier1_still_blocks():
    rows = hpk_clean() + [row(NI, -44_261_160, "2025-01-01", "2025-12-31",
                            "2026-05-01", "KA", "10-K/A")]
    _, reg = run(rows)
    e = [x for x in reg.entries() if x.tag == NI][0]
    assert e.compared_tier == 1 and "10-K/A" in e.forms


def test_form_tier_agrees_with_pit():
    from asymx import pit
    for f in ("10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT", "10-QT", "8-K", "8-K/A",
              "DEF 14A", "DEFA14A", "S-3", "", None):
        assert B.form_tier({"form": f}) == pit.form_tier({"form": f}), f


def test_determinism_preserved_under_tier_restriction():
    rows = hpk_clean() + [row(NI, 18_963_000_000, "2025-01-01", "2025-12-31",
                            "2026-04-30", "P", "DEF 14A"),
                        row(NI, -29_531_000, "2025-01-01", "2025-09-30",
                            "2026-11-13", "NEW", "10-Q")]
    a, ra = run(rows)
    b, rb = run(list(reversed(rows)))
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert json.dumps(ra.as_dict(), sort_keys=True) == json.dumps(rb.as_dict(), sort_keys=True)