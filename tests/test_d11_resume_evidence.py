"""D11 evidence: an export aborted mid-way, then resumed. Run with -v for the evidence list.
(a) completed chunks are not re-fetched; (b) resume starts after the last confirmed raw_fact_id;
(c) the final row count reconciles to the scoped count; (d) a corrupted chunk is detected and
re-fetched; plus the contracted chunk metadata and a cutoff frozen and identical in every chunk."""
import os, sys, json, hashlib
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import snapshot as SN, egress_guard
from tests.test_snapshot import FakeConn, CUT

SCOPED = dict(undimensioned_rows=7, dimensioned_rows=2, quarantined_rows=1)


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


@pytest.fixture()
def run(tmp_path):
    out = str(tmp_path / "snap")
    m1 = egress_guard.Meter(budget=500)
    with pytest.raises(egress_guard.EgressBudgetExceeded):          # abort mid-export
        SN.export(FakeConn(meter=m1), out, cutoff=CUT, chunk_rows=3, snapshot_id="d11", meter=m1,
                  scoped_count=SCOPED)
    prog = json.load(open(os.path.join(out, "progress.json")))
    before = {c["file"]: (_sha(os.path.join(out, c["file"])),
                          os.stat(os.path.join(out, c["file"])).st_mtime_ns) for c in prog["chunks"]}
    conn = FakeConn()
    meta = SN.export(conn, out, cutoff=CUT, chunk_rows=3, snapshot_id="d11", scoped_count=SCOPED)
    return out, prog, before, conn, meta


def test_a_completed_chunks_are_not_refetched_or_rewritten(run):
    out, prog, before, conn, meta = run
    assert before
    for rec in prog["chunks"]:
        p = os.path.join(out, rec["file"])
        assert (_sha(p), os.stat(p).st_mtime_ns) == before[rec["file"]]       # untouched on disk
        assert not any(lo < rec["last_id"] <= hi and ph == rec["phase"] and (lo, hi) == (lo, rec["last_id"])
                       for ph, lo, hi, _ in conn.calls), "a completed range was requested again"


def test_b_resume_starts_after_the_last_confirmed_fact_id(run):
    out, prog, before, conn, meta = run
    last = {}
    for c in prog["chunks"]:
        last[c["phase"]] = c["last_id"]
    for ph, lo, hi, _ in conn.calls:
        if ph in last:
            assert lo == last[ph], f"{ph}: resumed at {lo}, last confirmed id was {last[ph]}"
            break
    else:
        pytest.fail("resume did not continue the interrupted phase")


def test_c_final_row_count_reconciles_to_the_scoped_count(run):
    meta = run[4]
    assert meta["reconciliation"]["matches"] is True
    assert meta["total_rows"] == sum(SCOPED.values())
    assert meta["total_rows"] == sum(c["rows"] for c in meta["chunks"])


def test_d_corrupted_chunk_is_detected_and_refetched(run):
    out, _, _, _, meta = run
    os.remove(os.path.join(out, "meta.json"))
    victim = meta["chunks"][0]
    with open(os.path.join(out, victim["file"]), "ab") as f:
        f.write(b"x")
    conn = FakeConn()
    again = SN.export(conn, out, cutoff=CUT, chunk_rows=3, snapshot_id="d11", scoped_count=SCOPED)
    assert any(hi == victim["last_id"] for _, _, hi, _ in conn.calls)
    assert again["manifest_sha256"] == meta["manifest_sha256"]


def test_chunk_metadata_fields_and_frozen_cutoff_identical_everywhere(run):
    out, _, _, _, meta = run
    need = {"phase", "n", "first_id", "last_id", "rows", "bytes", "file_bytes", "sha256", "file",
            "cutoff", "snapshot_id"}
    for c in meta["chunks"]:
        assert need <= set(c), need - set(c)
    assert {c["cutoff"] for c in meta["chunks"]} == {str(CUT)} == {meta["cutoff"]}
    assert {c["snapshot_id"] for c in meta["chunks"]} == {"d11"}
    plan = json.load(open(os.path.join(out, "plan.json")))
    assert plan["cutoff"] == str(CUT)               # frozen before the first chunk
