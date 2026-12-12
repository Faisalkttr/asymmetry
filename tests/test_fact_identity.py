import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import facts_store as fs
from asymx.ingest.sec import raw_fact_rows


def _obs(**kw):
    base = dict(cik="1", source_kind="companyfacts", accession="A1", taxonomy="us-gaap",
                tag="Revenues", unit="USD", period_start="2026-01-01",
                period_end="2026-06-30", fy=2026, fp="Q2", form="10-Q",
                frame=None, dimension_key="", value=100.0, filed_at="2026-08-10")
    base.update(kw)
    return base


def test_duration_distinguishes_quarter_from_ytd():
    """THE defect: Q2 three-month and six-month share end/fp/accession."""
    q2 = _obs(period_start="2026-04-01", value=120.0)
    h1 = _obs(period_start="2026-01-01", value=220.0)
    assert fs.context_hash(q2) != fs.context_hash(h1)
    ins, dedup, conf = fs.plan_inserts([q2, h1], {})
    assert len(ins) == 2 and dedup == 0 and conf == []


def test_exact_duplicate_is_idempotent():
    a = _obs()
    ins, dedup, conf = fs.plan_inserts([a], {})
    assert len(ins) == 1
    existing = {fs.context_hash(a): {fs._dec(a["value"])}}
    ins2, dedup2, conf2 = fs.plan_inserts([_obs()], existing)
    assert ins2 == [] and dedup2 == 1 and conf2 == []


def test_contradiction_is_surfaced_not_merged():
    a, b = _obs(value=100.0), _obs(value=999.0)
    ins, dedup, conf = fs.plan_inserts([a, b], {})
    assert len(ins) == 2, "both observations must be preserved"
    assert dedup == 0
    assert len(conf) == 1
    assert conf[0]["existing_value"] == fs._dec(100.0)
    assert conf[0]["incoming_value"] == fs._dec(999.0)


def test_value_not_part_of_identity():
    assert fs.context_hash(_obs(value=1.0)) == fs.context_hash(_obs(value=2.0))


def test_hash_stable_to_field_order():
    a = _obs()
    b = dict(reversed(list(a.items())))
    assert fs.context_hash(a) == fs.context_hash(b)


def test_dimension_and_unit_are_part_of_identity():
    assert fs.context_hash(_obs()) != fs.context_hash(_obs(dimension_key="Segment=A"))
    assert fs.context_hash(_obs()) != fs.context_hash(_obs(unit="USD/shares"))


def test_reconciliation_identity_holds():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 120, "start": "2026-04-01", "end": "2026-06-30", "fy": 2026, "fp": "Q2",
         "form": "10-Q", "accn": "A1", "filed": "2026-08-10"},
        {"val": 220, "start": "2026-01-01", "end": "2026-06-30", "fy": 2026, "fp": "Q2",
         "form": "10-Q", "accn": "A1", "filed": "2026-08-10"},
        {"val": 5, "end": "2026-06-30"},                      # no filed -> skipped
    ]}}}}}
    p = raw_fact_rows("1", cf)
    ins, dedup, conf = fs.plan_inserts(p["rows"], {})
    assert p["source_count"] == 3 and p["skipped"] == 1
    assert p["source_count"] == len(ins) + dedup + p["skipped"]


def test_all_forms_preserved_in_raw_layer():
    cf = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"val": 1, "start": "2026-01-01", "end": "2026-03-31", "form": "S-1",
         "accn": "S1", "filed": "2026-05-01"},
        {"val": 2, "start": "2026-01-01", "end": "2026-03-31", "form": "10-Q",
         "accn": "Q1", "filed": "2026-05-02"},
    ]}}}}}
    p = raw_fact_rows("1", cf)
    assert p["source_count"] == 2 and len(p["rows"]) == 2
