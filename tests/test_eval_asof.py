"""Evaluation-clock resolution + the CAG staleness regression (rev 2, 1 Jan 2027)."""
import os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import eval_asof as EA
from asymx.engines import survival_rules as R

D0 = "2026-12-17"          # baseline asof and snapshot cutoff
LATER = "2027-01-01"       # the reset-day wall clock
META2 = {"cutoff": D0}     # format /2 key
META1 = {"asof": D0}       # legacy /1 key


def test_compare_mode_pins_to_baseline_asof_not_wall_clock():
    got = EA.resolve_asof(compare_baseline={"provenance": {"asof": D0}},
                          snapshot_meta=META2, source_kind="snapshot",
                          env={}, today=LATER)
    assert got["asof"] == D0 and got["source"] == "baseline" and got["meta_key"] == "cutoff"


def test_legacy_asof_key_accepted_and_reported():
    got = EA.resolve_asof(compare_baseline={"asof": D0}, snapshot_meta=META1,
                          source_kind="snapshot", env={}, today=LATER)
    assert got["asof"] == D0 and got["meta_key"] == "asof"


def test_snapshot_meta_without_any_cutoff_key_raises():
    with pytest.raises(EA.EvalAsOfError, match="neither 'cutoff' nor 'asof'"):
        EA.resolve_asof(snapshot_meta={"format": "asymx-facts-snapshot/2"},
                        source_kind="snapshot", env={}, today=LATER)


def test_compare_mode_refuses_snapshot_older_than_baseline():
    with pytest.raises(EA.EvalAsOfError, match="cannot reproduce the baseline"):
        EA.resolve_asof(compare_baseline={"provenance": {"asof": D0}},
                        snapshot_meta={"cutoff": "2026-12-01"},
                        source_kind="snapshot", env={}, today=LATER)


def test_compare_mode_requires_baseline_asof():
    with pytest.raises(EA.EvalAsOfError, match="carry its asof"):
        EA.resolve_asof(compare_baseline={"provenance": {}}, snapshot_meta=META2,
                        source_kind="snapshot", env={}, today=LATER)


def test_explicit_override_may_not_redate_compare_mode():
    with pytest.raises(EA.EvalAsOfError, match="may not be re-dated"):
        EA.resolve_asof(compare_baseline={"provenance": {"asof": D0}},
                        snapshot_meta=META2, source_kind="snapshot",
                        env={"ASYMX_ASOF": "2026-11-30"}, today=LATER)


def test_explicit_override_equal_to_baseline_is_accepted_and_flagged():
    got = EA.resolve_asof(compare_baseline={"provenance": {"asof": D0}},
                          snapshot_meta=META2, source_kind="snapshot",
                          env={"ASYMX_ASOF": D0}, today=LATER)
    assert got["asof"] == D0 and got["source"] == "baseline" and got["explicit_matched"]


def test_explicit_override_still_wins_outside_compare_mode():
    got = EA.resolve_asof(snapshot_meta=META2, source_kind="snapshot",
                          env={"ASYMX_ASOF": "2026-06-30"}, today=LATER)
    assert got == dict(asof="2026-06-30", source="explicit", meta_key=None,
                       explicit_matched=False)


def test_snapshot_replay_uses_cutoff_not_wall_clock():
    got = EA.resolve_asof(snapshot_meta=META2, source_kind="snapshot",
                          env={}, today=LATER)
    assert got == dict(asof=D0, source="snapshot_cutoff", meta_key="cutoff",
                       explicit_matched=False)


def test_live_database_keeps_todays_clock():
    got = EA.resolve_asof(source_kind="database", env={}, today=LATER)
    assert got["asof"] == LATER and got["source"] == "live_today"


def test_bad_dates_raise():
    with pytest.raises(EA.EvalAsOfError):
        EA.resolve_asof(env={"ASYMX_ASOF": "not-a-date"}, today=LATER)


# ---- CAG-shaped staleness fixture -----------------------------------------
def _row(tag, v, end, filed, acc):
    return dict(cik="9999999", taxonomy="us-gaap", tag=tag, unit="USD", value=v,
                period_start=None, period_end=end, filed_at=filed,
                accession=acc, dimension_key="", form="10-K")


def cag_rows():
    # Cash, LTD and short-term borrowings file AFTER their period end, so the
    # 45-day future tolerance keeps them; fresh at both clocks.
    # Schedule and finance-lease rows are 199d old at D0 and 214d at LATER
    # against the 200-day staleness thresholds: they cross between the clocks.
    # ShortTermBorrowings is required: without it total_debt is incomplete and
    # net_debt is UNKNOWN even at D0.
    return [
        _row("CashAndCashEquivalentsAtCarryingValue", 100, "2026-09-08", "2026-10-20", "Q3"),
        _row("LongTermDebt", 7_000_000_000, "2026-09-08", "2026-10-20", "Q3"),
        _row("ShortTermBorrowings", 0, "2026-09-08", "2026-10-20", "Q3"),
        _row("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
             1_000_000_000, "2026-06-01", "2026-06-10", "K1"),
        _row("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
             1_000_000_000, "2026-06-01", "2026-06-10", "K1"),
        _row("FinanceLeaseLiabilityCurrent", 5, "2026-06-01", "2026-06-10", "K1"),
        _row("FinanceLeaseLiabilityNoncurrent", 7, "2026-06-01", "2026-06-10", "K1"),
    ]


def test_fixture_survives_future_date_tolerance_at_both_clocks():
    for asof in (D0, LATER):
        fs = R.FactSet(cag_rows(), asof)
        assert len(fs._obs) == 7, f"row dropped at {asof}"


def test_staleness_crosses_between_the_two_clocks():
    m0, m1 = R.maturity_24m(R.FactSet(cag_rows(), D0)), R.maturity_24m(R.FactSet(cag_rows(), LATER))
    n0, n1 = R.net_debt(R.FactSet(cag_rows(), D0)), R.net_debt(R.FactSet(cag_rows(), LATER))
    assert m0.status == "TRIGGERED" and m1.status == "UNKNOWN"
    assert n0.status == "CLEARED" and n1.status == "UNKNOWN"
    assert any("stale" in x for x in m1.missing_inputs)


def test_compare_mode_clock_reproduces_baseline_statuses():
    resolved = EA.resolve_asof(compare_baseline={"provenance": {"asof": D0}},
                               snapshot_meta=META2, source_kind="snapshot",
                               env={}, today=LATER)
    fs = R.FactSet(cag_rows(), resolved["asof"])
    assert R.maturity_24m(fs).status == "TRIGGERED"
    assert R.net_debt(fs).status == "CLEARED"
