"""quality-v1.1 basis-consistency guard: the client's 5 proposed + 8 additional tests."""
import os, sys, json
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import quality_rules as Q
from asymx.engines import basis as B
from asymx.engines.survival_rules import FactSet

ASOF = "2026-12-17"
NI, OCF, ASSETS, SBC = Q.NI, Q.OCF, Q.ASSETS, Q.SBC
REV = Q.REV_TAGS[0]


def row(tag, v, start, end, filed, acc, cik="1567900", unit="USD"):
    return dict(cik=cik, taxonomy="us-gaap", tag=tag, unit=unit, value=v,
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form="10-Q")


def inst(tag, v, end, filed, acc, cik="1567900"):
    return row(tag, v, None, end, filed, acc, cik)


def ttm(tag, annual, ytd, prior, cik="1567900"):
    return [row(tag, annual, "2025-01-01", "2025-12-31", "2026-02-20", "K1", cik),
            row(tag, ytd, "2026-01-01", "2026-09-30", "2026-11-01", "Q3", cik),
            row(tag, prior, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P", cik)]


def clean(cik="1567900"):
    rows = []
    for tag, v in ((NI, 100e6), (OCF, 130e6), (REV, 1000e6), (Q.CAPEX, 30e6),
                   (SBC, 5e6), (Q.EBIT, 200e6)):
        rows += ttm(tag, v, v * .75, v * .75, cik)
    rows += [inst(ASSETS, 1000e6, "2025-12-31", "2026-02-20", "K1", cik),
             inst(ASSETS, 800e6, "2024-12-31", "2025-02-20", "K0", cik)]
    return rows


def aloy_ni_only():
    """Prior-year NI leg restated ~10x with a sign flip; assets untouched."""
    return clean() + [row(NI, -29_531_000, "2025-01-01", "2025-09-30", "2026-11-13", "NEW")]


def aloy_like():
    """NI sign-flip restatement AND an assets restatement filed 2026-05-20."""
    return aloy_ni_only() + [inst(ASSETS, 93_389_000, "2025-12-31", "2026-05-20", "NEWA")]


def run(rows, asof=ASOF, ticker="ALOY", scales=None, verifications=None):
    reg = B.scan(rows, asof, scales=scales, verifications=verifications)
    return Q.evaluate_tier1(FactSet(rows, asof), ticker, basis=reg), reg


# ---- proposed tests 1-5 ---------------------------------------------------
def test_1_discontinuity_flagged_with_both_accessions():
    # Assets: 1,000M -> 93.389M, same sign, ratio 10.7 -> magnitude discontinuity.
    _, reg = run(aloy_like())
    e = [x for x in reg.entries() if x.tag == ASSETS][0]
    assert B.FLAG_CHANGE in e.kinds and e.status == B.UNVERIFIED
    assert {e.pairs[0]["accession_1"], e.pairs[0]["accession_2"]} == {"K1", "NEWA"}
    assert e.pairs[0]["ratio"] > 1.5
    assert e.filed_dates == ["2026-02-20", "2026-05-20"]
    # The NI fixture is a sign reversal, so it carries the sign flag, not magnitude.
    ni = [x for x in reg.entries() if x.tag == NI][0]
    assert B.FLAG_SIGN in ni.kinds
    assert {ni.pairs[0]["accession_1"], ni.pairs[0]["accession_2"]} == {"Q3P", "NEW"}


def test_2_ttm_crossing_unresolved_basis_is_unknown():
    out, _ = run(aloy_like())
    assert out["accruals"]["state"] == "UNKNOWN"
    assert B.REASON_TTM in out["accruals"]["reasons"]
    assert out["cfo_conversion"]["state"] == "UNKNOWN"


def test_3_asset_average_crossing_unresolved_basis_is_unknown():
    rows = clean() + [inst(ASSETS, 93_389_000, "2025-12-31", "2026-05-20", "NEWA")]
    out, _ = run(rows)
    assert out["accruals"]["state"] == "UNKNOWN"
    assert B.REASON_ASSETS in out["accruals"]["reasons"]


def test_4_subthreshold_rounding_does_not_fire():
    rows = clean() + [row(NI, 75_020_000, "2025-01-01", "2025-09-30", "2026-11-13", "RND")]
    out, reg = run(rows)
    assert len(reg) == 0
    assert out["accruals"]["state"] in ("AVAILABLE", "PARTIAL")


def test_5_consistent_company_unaffected():
    a, _ = run(clean())
    b = Q.evaluate_tier1(FactSet(clean(), ASOF), "ALOY")
    for k in Q.TIER1_KEYS:
        assert a[k]["state"] == b[k]["state"] and a[k]["value"] == b[k]["value"]


# ---- additional tests 6-13 ------------------------------------------------
def test_6_negative_to_positive_sign_reversal():
    rows = clean() + [row(NI, 3_000_000, "2025-01-01", "2025-09-30", "2026-11-13", "SIGN")]
    rows = [r for r in rows if not (r["tag"] == NI and r["accession"] == "Q3P")]
    rows += [row(NI, -2_000_000, "2025-01-01", "2025-09-30", "2025-11-01", "Q3P")]
    _, reg = run(rows)
    e = [x for x in reg.entries() if x.tag == NI][0]
    assert B.FLAG_SIGN in e.kinds


def test_7_zero_to_material_change():
    rows = clean() + [row(NI, 0, "2025-01-01", "2025-09-30", "2026-11-13", "ZERO")]
    _, reg = run(rows)
    assert B.FLAG_ZERO in [k for e in reg.entries() if e.tag == NI for k in e.kinds]


def test_8_tiny_denominators_immaterial_rounding():
    # compare() returns (kind, ratio, is_blocking).
    # Decision A: ratio >= 1.5x but below materiality is a WARNING and must not block.
    assert B.compare(3_000, 0) == (None, None, False)

    kind, ratio, blocking = B.compare(-4_000, 2_000)
    assert kind == B.FLAG_WARNING_SUB_MATERIAL
    assert ratio == 2
    assert blocking is False

    assert B.compare(0, 500_000)[0] == B.FLAG_ZERO


def test_9_verified_restatement_complete_series_recomputes():
    rows = aloy_like()
    # EVERY NI leg re-reported on the restated basis, including the prior-YTD leg.
    rows += [row(NI, -44_261_160, "2025-01-01", "2025-12-31", "2026-11-20", "RK"),
             row(NI, -174_075_000, "2026-01-01", "2026-09-30", "2026-11-20", "RQ"),
             row(NI, -29_531_000, "2025-01-01", "2025-09-30", "2026-11-20", "RP"),
             inst(ASSETS, 93_389_000, "2024-12-31", "2026-11-20", "RA0"),
             inst(ASSETS, 93_389_000, "2025-12-31", "2026-11-20", "RA1")]
    # Verification is PER KEY. Re-reporting the annual and current-YTD legs creates
    # discontinuities on those keys too (2.26x and 2.32x sign flips), so each must
    # carry the verification. Declaring only the prior-YTD leg restated leaves the
    # other two unresolved and the calculation stays blocked — see test_9b.
    cf = "2026-11-20"
    ver = {}
    for ps, pe in (("2025-01-01", "2025-12-31"),
                   ("2026-01-01", "2026-09-30"),
                   ("2025-01-01", "2025-09-30")):
        ver[("1567900", NI, ps, pe)] = dict(
            status=B.VERIFIED_RESTATEMENT, consistent_from=cf,
            evidence="restated comparatives, accessions RK/RQ/RP")
    for pe in ("2024-12-31", "2025-12-31"):
        ver[("1567900", ASSETS, "", pe)] = dict(
            status=B.VERIFIED_RESTATEMENT, consistent_from=cf,
            evidence="restated balance sheet, accessions RA0/RA1")
    out, _ = run(rows, verifications=ver)
    # The basis block lifts: no basis reason survives on the NI-dependent factor.
    assert out["cfo_conversion"]["state"] != "UNKNOWN"
    assert not any(r in out["cfo_conversion"]["reasons"]
                   for r in (B.REASON_TTM, B.REASON_INCOMPLETE, B.REASON_BOUNDARY))
    # Restated NI TTM = -44,261,160 - 174,075,000 + 29,531,000 = -188,805,160, so the
    # ratio is suppressed for negative earnings rather than blocked for basis.
    assert out["cfo_conversion"]["state"] == "PARTIAL"
    assert "NEAR_ZERO_DENOMINATOR" in out["cfo_conversion"]["flags"]
    # Accruals is still suppressed, but by the magnitude guard, not the basis guard.
    assert "IMPLAUSIBLE_MAGNITUDE" in out["accruals"]["flags"]
    assert B.REASON_TTM not in out["accruals"]["reasons"]


def test_9b_verified_restatement_incomplete_series_still_blocked():
    ver = {("1567900", NI, "2025-01-01", "2025-09-30"):
           dict(status=B.VERIFIED_RESTATEMENT, consistent_from="2026-11-20",
                evidence="only the prior leg restated; annual and YTD not replaced")}
    out, _ = run(aloy_like(), verifications=ver)
    assert out["cfo_conversion"]["state"] == "UNKNOWN"
    assert B.REASON_INCOMPLETE in out["cfo_conversion"]["reasons"]


def test_10_entity_change_requires_new_continuity_segment():
    rows = aloy_like() + [row(NI, -44_261_160, "2025-01-01", "2025-12-31", "2026-11-20", "EK")]
    ver = {("1567900", NI, "2025-01-01", "2025-09-30"):
           dict(status=B.VERIFIED_ENTITY_CHANGE, boundary_filed_at="2026-06-01",
                evidence="reverse merger; predecessor/successor boundary")}
    out, _ = run(rows, verifications=ver)
    assert out["cfo_conversion"]["state"] == "UNKNOWN"
    assert B.REASON_BOUNDARY in out["cfo_conversion"]["reasons"]


def test_11_unaffected_cfo_stays_available_when_ni_inconsistent():
    out, _ = run(aloy_like())
    assert out["sbc_cfo"]["state"] in ("AVAILABLE", "PARTIAL")
    assert out["sbc_cfo"]["value"] is not None
    assert B.REASON_TTM not in out["sbc_cfo"]["reasons"]


def test_12_historical_pit_before_newer_filing_unchanged():
    rows = aloy_ni_only()                      # assets carry no discontinuity here
    early, reg = run(rows, asof="2026-10-31")
    base = Q.evaluate_tier1(FactSet(rows, "2026-10-31"), "ALOY")
    assert len(reg) == 0
    for k in Q.TIER1_KEYS:
        assert early[k]["state"] == base[k]["state"] and early[k]["value"] == base[k]["value"]


def test_13_repeated_execution_identical():
    rows = aloy_like()
    a, ra = run(rows)
    b, rb = run(list(reversed(rows)))
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert json.dumps(ra.as_dict(), sort_keys=True) == json.dumps(rb.as_dict(), sort_keys=True)
