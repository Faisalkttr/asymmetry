from asymx import facts_store as F


def test_scoping_keeps_reconciliation_balanced():
    rows = [dict(tag="A", value=1), dict(tag="B", value=2), dict(tag="A", value=3)]
    payload = dict(rows=rows, source_count=5, skipped=2)      # 5 source = 3 rows + 2 skipped
    scoped = F.scope_payload(payload, {"A"})
    assert [r["tag"] for r in scoped["rows"]] == ["A", "A"]
    assert scoped["out_of_scope"] == 1
    assert scoped["source_count"] == len(scoped["rows"]) + scoped["skipped"]
