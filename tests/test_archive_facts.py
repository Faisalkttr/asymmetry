import sys, os, json
from datetime import date, datetime
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import archive_facts as A


def row(i, **kw):
    r = dict(raw_fact_id=i, cik="1", tag="Revenues", value=Decimal("1234.50"),
             period_start=date(2015, 1, 1), period_end=date(2015, 12, 31), filed_at=date(2016, 2, 1),
             ingested_at=datetime(2026, 12, 1, 10, 0, 0), quarantined=False, run_id=None, decimals=-3)
    r.update(kw); return r


def test_encode_is_deterministic_and_roundtrips():
    rows = [row(1), row(2, tag="Assets")]
    b1, s1, n1 = A.encode_chunk(rows)
    b2, s2, n2 = A.encode_chunk(rows)
    assert b1 == b2 and s1 == s2 == A.sha256(b1) and n1 == n2 == 2
    lines = A.decode_chunk(b1)
    assert [json.loads(x)["raw_fact_id"] for x in lines] == [1, 2]
    assert json.loads(lines[0])["value"] == "1234.50"         # Decimal keeps its exact text


def test_compare_detects_missing_and_different_rows():
    rows = [row(1), row(2)]
    lines = [A.canon(r) for r in rows]
    same = {r["raw_fact_id"]: A.canon(r) for r in rows}
    assert A.compare_lines(lines, same)[:2] == (True, 2)
    changed = dict(same); changed[2] = A.canon(row(2, value=Decimal("9")))
    ok, m, miss, bad = A.compare_lines(lines, changed)
    assert (ok, m, miss, bad) == (False, 1, 0, 1)
    gone = {1: same[1]}
    assert A.compare_lines(lines, gone)[0] is False
    assert A.compare_lines(lines, gone, allow_missing=True)[0] is True
    assert A.compare_lines(lines, {1: same[1], 2: changed[2]}, allow_missing=True)[0] is False


def test_confirm_token_is_bound_to_the_manifest():
    assert A.confirm_token(2017, "abcdef1234567890") == "DELETE-2017-abcdef12"
    assert A.confirm_token(2017, "ffffffff00") != A.confirm_token(2017, "abcdef1234")


def test_keys_are_scoped_by_cut_year():
    assert A.chunk_key(2017, 2015) == "archive/facts_raw/before-2017/period-2015.jsonl.gz"
    assert A.manifest_key(2017).endswith("before-2017/manifest.json")


def test_delete_requires_gate_text_in_job():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "jobs", "archive_facts.py")).read()
    assert src.index("confirm_token") < src.index("DELETE FROM facts_raw")
    assert src.count("DELETE FROM facts_raw WHERE raw_fact_id = ANY") == 1   # ids from the archive only


def test_status_files_live_outside_the_lockable_archive_prefix():
    assert A.chunk_key(2017, 2015).startswith("archive/")
    assert A.manifest_key(2017).startswith("archive/")
    assert A.verified_key(2017).startswith("archive-status/")
    assert A.deleted_key(2017).startswith("archive-status/")


def test_job_input_cleaner_accepts_pasted_labels():
    import importlib.util
    spec = importlib.util.spec_from_file_location("af", os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs", "archive_facts.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    assert m._clean("before_year", "before_year=2017") == "2017"
    assert m._clean("before_year", " 2017 ") == "2017"
    assert m._clean("mode", "MODE=export") == "export"
    assert m._clean("confirm", "") == ""
