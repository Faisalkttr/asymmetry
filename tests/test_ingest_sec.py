import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.ingest.sec import SEC

def test_sec_rejects_placeholder_ua():
    try:
        SEC("ASYM-X you@yourdomain.com")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "real contact email" in str(e)

def test_sec_accepts_real_email():
    sec = SEC("ASYM-X Research john.doe@example.com")
    assert sec.s.headers["User-Agent"] == "ASYM-X Research john.doe@example.com"
