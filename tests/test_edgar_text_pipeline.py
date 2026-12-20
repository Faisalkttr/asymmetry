"""EDGAR text pipeline tests on canned HTTP payloads. No network, no Neon."""
import json, os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
import extract_edgar_text as X

ENV = {"EDGAR_CONTACT": "test@example.com"}

K_HTML = ("<html><body><p>Item 1. Business BUSINESSTEXT</p>"
          "<p>Item 1A. Risk Factors RISKTEXT</p>"
          "<p>Item 1B. Unresolved Staff Comments</p>"
          "<p>Item 7. Management's Discussion MDATEXT</p>"
          "<p>Item 7A. Quantitative Disclosures</p>"
          "<p>Item 8. Financial Statements</p></body></html>")
Q_HTML = ("<html><body><p>Item 1. Financial</p>"
          "<p>Item 2. Management's Discussion QMDA</p>"
          "<p>Item 3. Quantitative</p></body></html>")

SUBS = {"filings": {"recent": {
    "form": ["10-K/A", "10-K", "10-Q"],
    "accessionNumber": ["0001-26-000001", "0001-26-000002", "0001-26-000003"],
    "filingDate": ["2026-03-10", "2026-02-20", "2026-05-01"],
    "primaryDocument": ["k1a.htm", "k1.htm", "q1.htm"],
    "reportDate": ["2025-12-31", "2025-12-31", "2026-03-31"]}}}


def fake_fetch(urls=None, counts=None):
    table = {
        "https://data.sec.gov/submissions/CIK0000771266.json": json.dumps(SUBS).encode(),
        "https://www.sec.gov/Archives/edgar/data/771266/000126000002/k1.htm": K_HTML.encode(),
        "https://www.sec.gov/Archives/edgar/data/771266/000126000003/q1.htm": Q_HTML.encode(),
    }
    table.update(urls or {})

    def f(url):
        if counts is not None:
            counts.append(url)
        return table[url]
    return f


ONE = [("KOPN", 771266, "test")]


def test_sections_extracted_with_correct_boundaries(tmp_path):
    s = X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))
    rec = json.load(open(os.path.join(str(tmp_path), "KOPN", "0001-26-000002_10-K.json")))
    assert "MDATEXT" in rec["sections"]["mda"] and "BUSINESSTEXT" not in rec["sections"]["mda"]
    assert "Item 7A" not in rec["sections"]["mda"]
    assert rec["sections"]["risk"] == "RISKTEXT"


def test_10q_uses_item2_and_records_missing_risk_section(tmp_path):
    X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))
    rec = json.load(open(os.path.join(str(tmp_path), "KOPN", "0001-26-000003_10-Q.json")))
    assert rec["sections"]["mda"] == "QMDA"
    assert rec["sections"]["risk"] is None
    assert "risk" in rec["section_missing"]


def test_amendments_excluded(tmp_path):
    X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))
    assert not os.path.exists(os.path.join(str(tmp_path), "KOPN", "0001-26-000001_10-K/A.json"))


def test_write_once_unchanged_then_immutability_violation(tmp_path):
    s1 = X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))
    assert len(s1["written"]) == 2 and s1["unchanged"] == []
    s2 = X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))
    assert s2["written"] == [] and len(s2["unchanged"]) == 2
    assert s1["manifest_sha"] == s2["manifest_sha"]
    p = os.path.join(str(tmp_path), "KOPN", "0001-26-000002_10-K.json")
    with open(p) as fh:
        rec = json.load(fh)
    rec["sections"]["mda"] = "TAMPERED"
    with open(p, "w") as fh:
        json.dump(rec, fh)
    with pytest.raises(RuntimeError, match="immutability violation"):
        X.main(tickers=ONE, fetch=fake_fetch(), env=dict(ENV), out_dir=str(tmp_path))


def test_missing_contact_env_refuses(tmp_path):
    with pytest.raises(SystemExit):
        X.main(tickers=ONE, fetch=fake_fetch(), env={}, out_dir=str(tmp_path))


def test_request_budget_truncates(tmp_path):
    counts = []
    s = X.main(tickers=ONE, fetch=fake_fetch(counts=counts), env=dict(ENV),
               out_dir=str(tmp_path), max_requests=2)
    assert s["truncated"] is True
    assert len(counts) == 2


def test_errors_are_counted_not_silent(tmp_path):
    def boom(url):
        raise OSError("dns blocked")
    s = X.main(tickers=ONE, fetch=boom, env=dict(ENV), out_dir=str(tmp_path))
    assert s["errors"] and s["written"] == []
