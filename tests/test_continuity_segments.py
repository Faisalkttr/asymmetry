"""ALOY reverse recapitalization: successor supersedes, predecessor is excluded,
and a historical evaluation before the boundary is unchanged."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import basis as B

CIK = "1567900"
NI = "NetIncomeLoss"
BOUNDARY = "2026-02-24"


def row(v, filed, acc, start="2025-01-01", end="2025-09-30", form="10-Q", tag=NI):
    return dict(cik=CIK, taxonomy="us-gaap", tag=tag, unit="USD", value=v,
                period_start=start, period_end=end, filed_at=filed, accession=acc,
                dimension_key="", form=form)


def aloy_rows():
    return [
        row(-2_819_009, "2025-10-16", "PRE-Q3"),        # Blackboxstocks
        row(-29_531_000, "2026-05-20", "SUC-Q1"),       # REalloys comparative
        row(-29_531_000, "2026-08-13", "SUC-Q2"),
        row(-29_531_000, "2026-11-13", "SUC-Q3"),
    ]


def test_boundary_is_recorded_with_primary_evidence():
    seg = B.CONTINUITY_SEGMENTS[CIK]
    assert seg["boundary_filed_at"] == BOUNDARY
    assert seg["accounting_acquirer"] == "REalloys Inc."
    assert "ASC 805" in seg["evidence"] and "0001628280-26-073547" in seg["evidence"]


def test_successor_evaluation_excludes_predecessor():
    reg = B.scan(aloy_rows(), "2026-12-19")
    assert len(reg) == 0, [e.to_dict() for e in reg.entries()]
    assert reg.segments[CIK] == "successor"
    assert reg.blocking(NI, "2025-01-01", "2025-09-30") is None


def test_predecessor_evaluation_is_unchanged():
    reg = B.scan(aloy_rows(), "2025-12-31")
    assert len(reg) == 0                      # only one predecessor row visible
    assert reg.segments[CIK] == "predecessor"


def test_without_segment_the_discontinuity_blocks():
    reg = B.scan(aloy_rows(), "2026-12-19", segments={})
    assert len(reg) == 1
    assert reg.blocking(NI, "2025-01-01", "2025-09-30") == B.REASON_TTM


def test_entity_change_status_honours_exclusion():
    ver = {(CIK, NI, "2025-01-01", "2025-09-30"): dict(
        status=B.VERIFIED_ENTITY_CHANGE, boundary_filed_at=BOUNDARY,
        exclude_accessions=["PRE-Q3"], evidence="accounting acquirer is REalloys")}
    reg = B.scan(aloy_rows(), "2026-12-19", verifications=ver, segments={})
    assert len(reg) == 0


def test_companies_without_segments_are_untouched():
    rows = [dict(r, cik="1009829") for r in aloy_rows()]
    a = B.scan(rows, "2026-12-19")
    b = B.scan(rows, "2026-12-19", segments={})
    assert json.dumps(a.as_dict(), sort_keys=True) == json.dumps(b.as_dict(), sort_keys=True)


def test_determinism_under_shuffle():
    import random
    rows = aloy_rows()
    ref = json.dumps(B.scan(rows, "2026-12-19").as_dict(), sort_keys=True)
    rng = random.Random(19)
    for _ in range(20):
        s = rows[:]
        rng.shuffle(s)
        assert json.dumps(B.scan(s, "2026-12-19").as_dict(), sort_keys=True) == ref
