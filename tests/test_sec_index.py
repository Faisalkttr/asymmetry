import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.ingest.sec import _parse_idx

LINE_M = "0000001234|ACME CORP|10-K|2026-12-04|edgar/data/1234/0001-26-000001.txt"
LINE_C = "ACME CORP|0000001234|10-K|2026-12-04|edgar/data/1234/0001-26-000001.txt"
HEADER = "CIK|Company Name|Form Type|Date Filed|Filename"
SEP = "------------------------------------------"


def test_master_order_parsed():
    rows, order = _parse_idx(HEADER + "\n" + SEP + "\n" + LINE_M)
    assert len(rows) == 1 and order[0] == "cik"
    assert rows[0]["cik"] == "0000001234" and rows[0]["form"] == "10-K"


def test_company_order_parsed():
    rows, order = _parse_idx(HEADER + "\n" + SEP + "\n" + LINE_C)
    assert len(rows) == 1 and order[0] == "name"
    assert rows[0]["cik"] == "0000001234" and rows[0]["name"] == "ACME CORP"


def test_header_and_separator_excluded():
    rows, _ = _parse_idx(HEADER + "\n" + SEP)
    assert rows == []


def test_garbage_line_rejected():
    rows, _ = _parse_idx(LINE_M + "\nnot|a|valid|line|here")
    assert len(rows) == 1
