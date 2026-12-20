"""Reviewer close-outs 1, 2 and 4 (20 Dec): reader-side D9 safeguards, inference labelling and
override, and tag/dimension coverage verification on the resume path."""
import os, sys, json, datetime as dt
from decimal import Decimal
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import snapshot as SN, egress_guard
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet
from tests.test_snapshot import FakeConn
CUT = dt.date(2026, 12, 31)
from tests.test_basis_guard import clean, ASOF


def facts_from_clean(extra=()):
    out = []
    for i, r in enumerate(clean(), 1):
        out.append(dict(raw_fact_id=i, cik=1, taxonomy=r["taxonomy"], tag=r["tag"], unit=r["unit"],
                        value=Decimal(str(r["value"])), decimals=-3,
                        period_start=dt.date.fromisoformat(r["period_start"]) if r["period_start"] else None,
                        period_end=dt.date.fromisoformat(r["period_end"]), fy=2025, fp="FY",
                        form=r["form"], accession=r["accession"],
                        filed_at=dt.date.fromisoformat(r["filed_at"]), dimension_key=None,
                        quarantined=False))
    return out + list(extra)


def evaluate(snap_dir):
    snap = SN.Snapshot(snap_dir)
    rows = snap.rows(1, asof=ASOF)
    return json.dumps(Q.evaluate_tier1(FactSet([dict(r) for r in rows], ASOF), "T"),
                      sort_keys=True, default=str), snap


def export(tmp, facts, name, **kw):
    out = str(tmp / name)
    SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=4, snapshot_id=name, **kw)
    return out


def test_quarantined_row_in_a_snapshot_changes_no_factor_state(tmp_path):
    base = facts_from_clean()
    rev = next(f for f in base if f["tag"] == "Revenues" or "Revenue" in f["tag"])
    nxt = len(base) + 1
    poison = [dict(rev, raw_fact_id=nxt, value=Decimal("9" * 15), quarantined=True,
                   accession="POISON1", filed_at=dt.date(2026, 11, 20)),
              dict(base[0], raw_fact_id=nxt + 1, value=Decimal("-7" + "0" * 12), quarantined=True,
                   accession="POISON2", filed_at=dt.date(2026, 11, 21))]
    a, _ = evaluate(export(tmp_path, base, "plain"))
    b, snap = evaluate(export(tmp_path, base + poison, "poisoned"))
    assert a == b                                                    # no factor, flag or value moved
    assert len(snap.forensic_rows(1, "quarantined")) == 2           # and the rows really are present
    assert all(r["accession"] not in ("POISON1", "POISON2") for r in snap.rows(1))


def test_dimensioned_revenue_component_does_not_alter_consolidated_revenue(tmp_path):
    base = facts_from_clean()
    revs = [f for f in base if "Revenue" in f["tag"]]
    nxt = len(base) + 1
    comps = [dict(f, raw_fact_id=nxt + i, value=f["value"] * 3, dimension_key="Segment=Product",
                  accession=f["accession"] + "-DIM") for i, f in enumerate(revs)]
    a, _ = evaluate(export(tmp_path, base, "plain"))
    b, snap = evaluate(export(tmp_path, base + comps, "dimensioned"))
    assert a == b
    assert snap.forensic_rows(1, "dimensioned")
    assert all(not r["dimension_key"] for r in snap.rows(1))
    # and the reader never offers a pre-summed figure across dimensioned components
    assert not hasattr(snap, "sum_dimensions")


# ---- 2: derived reasons are inference; external records override, never merge ----------------
def _q(raw_id, tag, period_start):
    f = facts_from_clean()[0]
    return dict(f, raw_fact_id=raw_id, tag=tag, period_start=period_start, quarantined=True,
                accession=f"Q{raw_id}")


def test_derived_reason_is_labelled_inference_and_meta_says_so(tmp_path):
    out = export(tmp_path, facts_from_clean([_q(900, "Revenues", None)]), "inf")
    snap = SN.Snapshot(out)
    r = snap.forensic_rows(1, "quarantined")[0]
    assert r["quarantine_reason_basis"] == "DERIVED_FROM_RULE"
    assert r["quarantine_reason_is_recorded_fact"] is False
    assert "INFERENCE" in snap.meta["quarantine_reason_policy"]
    assert "overrides the inference" in snap.meta["quarantine_reason_policy"]


def test_external_reason_overrides_the_inference_and_is_not_merged(tmp_path):
    out = export(tmp_path, facts_from_clean([_q(900, "Revenues", None), _q(901, "Revenues", None)]), "ov")
    snap = SN.Snapshot(out, external_reasons={900: "DR-017 duplicate of amended filing"})
    rows = {r["raw_fact_id"]: r for r in snap.forensic_rows(1, "quarantined")}
    assert rows[900]["quarantine_reason"] == "DR-017 duplicate of amended filing"
    assert rows[900]["quarantine_reason_basis"] == "EXTERNAL_RECORD"
    assert rows[900]["quarantine_reason_is_recorded_fact"] is True
    assert "DEFECT_TAG" not in rows[900]["quarantine_reason"]          # no merge with the inference
    assert rows[901]["quarantine_reason_basis"] == "DERIVED_FROM_RULE"  # other rows keep inference


# ---- 4: coverage verified on every finalisation, including after a resume --------------------
def test_resumed_export_reverifies_tag_coverage_and_rejects_a_lost_tag_family(tmp_path):
    facts = facts_from_clean()
    n_tags = len({f["tag"] for f in facts})
    scoped = dict(undimensioned_rows=len(facts), dimensioned_rows=0, quarantined_rows=0,
                  distinct_tags=n_tags + 1)             # source has one more tag than we export
    out = str(tmp_path / "res")
    m1 = egress_guard.Meter(budget=500)
    with pytest.raises(egress_guard.EgressBudgetExceeded):
        SN.export(FakeConn(facts=facts, meter=m1), out, cutoff=CUT, chunk_rows=4,
                  snapshot_id="res", meter=m1, scoped_count=scoped)
    with pytest.raises(SN.SnapshotError, match="tag coverage"):
        SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=4, snapshot_id="res",
                  scoped_count=scoped)
    assert not os.path.exists(os.path.join(out, "meta.json"))          # nothing accepted


def test_resumed_export_with_matching_tags_records_the_coverage(tmp_path):
    facts = facts_from_clean()
    scoped = dict(undimensioned_rows=len(facts), dimensioned_rows=0, quarantined_rows=0,
                  distinct_tags=len({f["tag"] for f in facts}))
    out = str(tmp_path / "ok")
    m1 = egress_guard.Meter(budget=500)
    with pytest.raises(egress_guard.EgressBudgetExceeded):
        SN.export(FakeConn(facts=facts, meter=m1), out, cutoff=CUT, chunk_rows=4,
                  snapshot_id="ok", meter=m1, scoped_count=scoped)
    meta = SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=4, snapshot_id="ok",
                     scoped_count=scoped)
    assert meta["tag_coverage"]["matches"] is True


def test_dimensioned_row_in_the_core_phase_is_rejected(tmp_path):
    facts = facts_from_clean()
    class Leaky(FakeConn):                      # a source whose core query leaks a dimensioned row
        def execute(self, sql, args=None):
            res = super().execute(sql, args)
            if "FROM facts_raw" in sql and self.calls and self.calls[-1][0] == "core" and res.rows:
                res.rows[0] = dict(res.rows[0], dimension_key="Segment=X")
            return res
    with pytest.raises(SN.SnapshotError, match="dimensioned rows landed in the core phase"):
        SN.export(Leaky(facts=facts), str(tmp_path / "leak"), cutoff=CUT, chunk_rows=4, snapshot_id="l")
