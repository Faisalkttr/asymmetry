import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobs import coverage_screen as cs

ROW = dict(cik="1", ticker="ZZZ", sic="3570", name="Z Corp", exchange="NYSE")


class FakeSEC:
    def __init__(self, sic="3570"):
        self.sic = sic

    def submissions(self, cik):
        return {"sic": self.sic, "entityType": "operating",
                "filings": {"recent": {"form": ["10-K"], "filingDate": ["2026-03-01"]}}}

    def companyfacts(self, cik):
        return {"facts": {}}


def _patch(monkeypatch):
    log = []
    monkeypatch.setattr(cs.store, "set_sic_many", lambda *a: None)
    monkeypatch.setattr(cs.store, "set_screen", lambda dsn, cik, st, days, d: log.append(("screen", st)))
    monkeypatch.setattr(cs.universe, "persist", lambda dsn, res: log.append(("log", res.reason_code)))
    monkeypatch.setattr(cs, "_requeue", lambda dsn, cik: log.append(("requeue", cik)))
    return log


def test_stage_a_rejection_saves_verdict(monkeypatch):
    log = _patch(monkeypatch)
    assert cs.screen_one("", FakeSEC("6021"), ROW, date(2026, 12, 14)) == "rejected_a"
    assert log == [("log", "FINANCIAL_SECTOR_ROUTED"), ("screen", "INELIGIBLE")]


def test_stage_b_rejection_saves_verdict(monkeypatch):
    log = _patch(monkeypatch)
    assert cs.screen_one("", FakeSEC(), ROW, date(2026, 12, 14)) == "rejected_b"
    assert log == [("log", "INSUFFICIENT_QUARTER_HISTORY"), ("screen", "INELIGIBLE")]


def test_pass_is_left_for_daily_price_check(monkeypatch):
    log = _patch(monkeypatch)
    monkeypatch.setattr(cs.universe, "stage_b", lambda cf, today: ([], [], None, {}))
    assert cs.screen_one("", FakeSEC(), ROW, date(2026, 12, 14)) == "passed"
    assert log == [("requeue", "1")]
