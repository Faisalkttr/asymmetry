"""Zero-denominator guards: FUBO dilution / LYFT post-filing (1 Jan 2027).

Data-absence cases must return UNKNOWN with missing_inputs, never raise
DivisionByZero.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import survival_rules as R
from asymx import output_manifest as OM

ASOF = "2026-12-17"


def _row(tag, v, start, end, filed, unit="shares"):
    return dict(cik="1", taxonomy="us-gaap", tag=tag, unit=unit, value=v,
                period_start=start, period_end=end, filed_at=filed,
                accession="A1", dimension_key="", form="10-K")


def test_dilution_zero_prior_shares_unknown_not_raise():
    rows = [
        _row(R.BASIC, 0, "2024-10-01", "2025-09-30", "2025-11-01"),
        _row(R.BASIC, 100, "2025-10-01", "2026-09-30", "2026-11-01"),
    ]
    st = R.dilution(R.FactSet(rows, ASOF), 1)
    assert st.status == "UNKNOWN"
    assert any("zero" in x for x in st.missing_inputs)


def test_post_filing_zero_balance_sheet_shares_unknown_not_raise():
    rows = [
        _row(R.BS_SHARES, 0, None, "2026-09-30", "2026-10-20"),
        _row(R.COVER_SHARES, 100, None, "2026-10-15", "2026-10-20"),
    ]
    st = R.post_filing_issuance(R.FactSet(rows, ASOF))
    assert st.status == "UNKNOWN"
    assert any("zero" in x for x in st.missing_inputs)


def test_manifest_format_v2_written_v1_readable():
    assert OM.FORMAT == "asymx-quality-output/2"
    assert "asymx-quality-output/1" in OM.ACCEPTED_FORMATS
