import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.ingest.sec import _parse_idx, _norm_date

COMPANY_HDR = (
    "Description:           Daily Index of EDGAR Dissemination Feed by Company Name\n"
    "Last Data Received:    Dec 11, 2026\n"
    " \n"
    "Company Name                                                  Form Type   CIK\n"
    "      Date Filed  File Name\n"
    "--------------------------------------------------------------------------\n")

COMPANY_LINES = (
    "1802 N. Whitley, LLC                                          40-APP/A         2097840     20261211    edgar/data/2097840/0001193125-26-494098.txt\n"
    "683 Capital Partners, LP                                      SCHEDULE 13D/A   1380126     20261211    edgar/data/1380126/0001085146-26-000968.txt\n"
    "A.K.A. BRANDS HOLDING CORP.                                   8-K              1865107     20261211    edgar/data/1865107/0001628280-26-078664.txt")

MASTER = (
    "CIK|Company Name|Form Type|Date Filed|File Name\n"
    "--------------------------------------------------------------------------\n"
    "1000228|HENRY SCHEIN INC|4|20261204|edgar/data/1000228/0001193125-26-488362.txt\n"
    "100517|United Airlines Holdings, Inc.|8-A12B/A|20261204|edgar/data/100517/0001140361-26-047019.txt")

FORM_FIRST = (
    "Form Type   Company Name                                                  CIK\n"
    "      Date Filed  File Name\n"
    "--------------------------------------------------------------------------\n"
    "8-K         A.K.A. BRANDS HOLDING CORP.                                   1865107     20261211    edgar/data/1865107/0001628280-26-078664.txt")


def test_company_fixed_width_parsed():
    rows, fmt = _parse_idx(COMPANY_HDR + COMPANY_LINES)
    assert fmt == "fixed" and len(rows) == 3
    assert rows[0]["cik"] == "2097840" and rows[0]["form"] == "40-APP/A"
    assert rows[0]["name"] == "1802 N. Whitley, LLC"
    assert rows[0]["filed"] == "2026-12-11"
    assert rows[0]["path"].endswith("0001193125-26-494098.txt")


def test_multi_token_form_type():
    rows, _ = _parse_idx(COMPANY_HDR + COMPANY_LINES)
    assert rows[1]["form"] == "SCHEDULE 13D/A"
    assert rows[1]["name"] == "683 Capital Partners, LP"


def test_master_pipe_with_yyyymmdd():
    """Regression: an ISO-only date check rejected SEC's actual YYYYMMDD."""
    rows, fmt = _parse_idx(MASTER)
    assert fmt == "pipe" and len(rows) == 2
    assert rows[0]["cik"] == "1000228" and rows[0]["filed"] == "2026-12-04"
    assert rows[1]["form"] == "8-A12B/A"


def test_master_pipe_with_iso_still_accepted():
    rows, fmt = _parse_idx("CIK|Company Name|Form Type|Date Filed|File Name\n"
                           "0000001234|ACME CORP|10-K|2026-12-04|edgar/data/1234/x.txt")
    assert fmt == "pipe" and len(rows) == 1 and rows[0]["filed"] == "2026-12-04"


def test_form_first_ordering():
    rows, fmt = _parse_idx(FORM_FIRST)
    assert fmt == "fixed" and len(rows) == 1
    assert rows[0]["form"] == "8-K"
    assert rows[0]["name"] == "A.K.A. BRANDS HOLDING CORP."
    assert rows[0]["cik"] == "1865107"


def test_name_overflow_falls_back_to_offsets():
    line = ("X" * 61 + " " + "8-K".ljust(17) + "1865107".ljust(12)
            + "20261211".ljust(12) + "edgar/data/1865107/x.txt")
    rows, _ = _parse_idx(COMPANY_HDR + line)
    assert len(rows) == 1 and rows[0]["form"] == "8-K"
    assert rows[0]["name"] == "X" * 61


def test_headers_and_separators_excluded():
    assert _parse_idx(COMPANY_HDR)[0] == []


def test_garbage_rejected():
    assert _parse_idx("not|a|valid|line|here\nrandom text")[0] == []


def test_date_normalisation():
    assert _norm_date("20261211") == "2026-12-11"
    assert _norm_date("2026-12-11") == "2026-12-11"
    assert _norm_date("garbage") == ""