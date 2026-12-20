"""D8 Layer B: immutable output manifest."""
import os, sys, json, importlib
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import output_manifest as OM
from asymx import snapshot as SN
from tests.test_snapshot import FakeConn, _fact, CUT

F = ("accruals", "sbc_cfo")


def results():
    ev = dict(ni=dict(accession="A1", filed_at="2026-02-20", period_end="2025-12-31"),
              nested=[dict(cfo=dict(accession="A2", filed_at="2026-05-01", period_end="2026-03-31"))])
    return {"BBB": {f: dict(state="PARTIAL", value=0.1, raw_value=0.1, band="NONE",
                            flags=["Z", "A"], reasons=["r"], reason="Z", calculation_valid=True,
                            evidence=ev) for f in F},
            "AAA": {f: dict(state="UNKNOWN", value=None, flags=[], reasons=["x"], reason="x",
                            evidence={}) for f in F}}


def build(**kw):
    a = dict(evaluation_date="2026-12-19", policy_version="quality-v1.2",
             calculation_version="quality-v1.2", code_commit="abc123", source_cutoff="2026-12-17")
    a.update(kw)
    return OM.build(results(), F, **a)


def test_records_every_required_field():
    m = build(snapshot_meta=dict(snapshot_id="S1", manifest_sha256="f" * 64, cutoff="2026-12-17"),
              snapshot_run_id="99")
    for k in ("evaluation_date", "source_cutoff", "policy_version", "code_commit",
              "calculation_version", "input", "companies", OM.CHECKSUM_FIELD):
        assert k in m
    assert m["input"] == dict(kind="snapshot", snapshot_id="S1", snapshot_manifest_sha256="f" * 64,
                              snapshot_run_id="99", snapshot_cutoff="2026-12-17")
    row = m["companies"]["BBB"]["accruals"]
    assert row["state"] == "PARTIAL" and row["flags"] == ["A", "Z"] and row["reason_code"] == "Z"
    assert [r["accession"] for r in row["evidence_refs"]] == ["A1", "A2"]   # nested found, sorted
    assert m["companies"]["AAA"]["accruals"]["evidence_refs"] == []
    assert list(m["companies"]) == ["AAA", "BBB"]


def test_live_read_is_never_recorded_as_a_snapshot():
    m = build()
    assert m["input"]["kind"] == "live_database" and m["input"]["snapshot_id"] is None


def test_unrecorded_commit_is_explicit_not_blank():
    assert build(code_commit=None)["code_commit"] == "UNRECORDED"


def test_checksum_is_deterministic_and_input_sensitive():
    assert build()[OM.CHECKSUM_FIELD] == build()[OM.CHECKSUM_FIELD]
    assert build(code_commit="other")[OM.CHECKSUM_FIELD] != build()[OM.CHECKSUM_FIELD]


def test_write_verify_roundtrip_and_immutability(tmp_path):
    p = str(tmp_path / "m.json")
    OM.write(p, build())
    assert OM.verify(p)["policy_version"] == "quality-v1.2"
    with pytest.raises(OM.ManifestError, match="immutable"):
        OM.write(p, build())


def test_any_edit_after_writing_is_detected(tmp_path):
    p = str(tmp_path / "m.json")
    OM.write(p, build())
    m = json.load(open(p))
    m["companies"]["AAA"]["accruals"]["state"] = "AVAILABLE"      # tamper
    json.dump(m, open(p, "w"))
    with pytest.raises(OM.ManifestError, match="altered"):
        OM.verify(p)


def test_quality_job_emits_verified_manifest_tied_to_snapshot(tmp_path, monkeypatch, capsys):
    facts = [_fact(1, 1, "Revenues", "20000000", "2025-02-01")]
    out = str(tmp_path / "snap")
    SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=3, snapshot_id="q")
    monkeypatch.setenv("FACTS_SNAPSHOT", out)
    monkeypatch.setenv("SNAPSHOT_RUN_ID", "777")
    monkeypatch.setenv("GITHUB_SHA", "deadbeef")
    monkeypatch.delenv("NEON_DSN", raising=False)
    monkeypatch.chdir(tmp_path)
    m = importlib.import_module("jobs.measure_quality_tier1")
    try:
        m.main()
    except SystemExit:
        pass
    txt = capsys.readouterr().out
    assert "quality_tier1_output_manifest.json" in txt
    man = OM.verify(str(tmp_path / "quality_tier1_output_manifest.json"))
    assert man["input"]["snapshot_id"] == "q" and man["input"]["snapshot_run_id"] == "777"
    assert man["code_commit"] == "deadbeef" and man["universe_size"] == len(man["companies"])
    assert man["input"]["snapshot_manifest_sha256"] == SN.Snapshot(out).meta["manifest_sha256"]


def test_survival_job_emits_verified_manifest_tied_to_snapshot(tmp_path, monkeypatch, capsys):
    facts = [_fact(1, 1, "Revenues", "20000000", "2025-02-01")]
    out = str(tmp_path / "snap")
    SN.export(FakeConn(facts=facts), out, cutoff=CUT, chunk_rows=3, snapshot_id="sv")
    monkeypatch.setenv("FACTS_SNAPSHOT", out)
    monkeypatch.setenv("SNAPSHOT_RUN_ID", "888")
    monkeypatch.setenv("GITHUB_SHA", "cafe")
    monkeypatch.delenv("NEON_DSN", raising=False)
    monkeypatch.chdir(tmp_path)
    m = importlib.import_module("jobs.evaluate_survival_coverage")
    try:
        m.main()
    except SystemExit:
        pass
    assert "survival_output_manifest.json" in capsys.readouterr().out
    man = OM.verify(str(tmp_path / "survival_output_manifest.json"))
    assert man["engine"] == "survival" and man["policy_version"].startswith("survival-")
    assert man["input"]["snapshot_id"] == "sv" and man["input"]["snapshot_run_id"] == "888"
    assert len(man["factors"]) == 9
    assert all(set(r) == set(man["factors"]) for r in man["companies"].values())
    assert man["universe_size"] == len(man["companies"])
