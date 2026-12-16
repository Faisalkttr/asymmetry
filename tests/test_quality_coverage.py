"""Guard + state-rule tests for the quality coverage dry run. No DB, no SEC."""
import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
import measure_quality_coverage as Q
from asymx.ingest.sec import TAGS

ASOF = date(2026, 12, 17)


def test_quality_tags_ingested_and_recent_scoped():
    from asymx.ingest import sec
    assert set(Q.QUALITY_NEW_TAGS) == set(sec.QUALITY_TAGS)
    assert sec.QUALITY_TAGS <= sec.TAGSET and sec.QUALITY_TAGS <= sec.RECENT_SCOPED_TAGS
    assert not (sec.QUALITY_TAGS & sec.SURVIVAL_TAGS)


def o(tag, start, end, acc="K1", filed="2026-02-20"):
    return dict(tag=tag, period_start=start, period_end=end, accession=acc, filed_at=filed)


def test_annual_classifier_and_ttm():
    rows = [o("X", "2025-01-01", "2025-12-31"), o("X", "2026-01-01", "2026-09-30"),
            o("X", "2025-01-01", "2025-09-30", acc="K0")]
    assert Q.ttm_derivable(rows) is True
    assert Q.ttm_derivable(rows[:1]) == "annual_only" or Q.ttm_derivable(rows[:1]) is False
    assert Q.ttm_derivable(rows[:2]) is False          # prior YTD missing


def test_depth_windows():
    pts = ["2021-12-31", "2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
    assert len(Q.points_in_window(pts, 3, ASOF)) == 3
    assert len(Q.points_in_window(pts, 5, ASOF)) == 5


def test_na_rules():
    assert Q.na_override("gross_margin", "6010", True) is not None      # financial SIC
    assert Q.na_override("gross_margin", "6798", True) is not None      # REIT SIC (excluded by policy)
    for sic in ("6794", "6792", "6510", "6500", "6531"):                # operating businesses
        assert Q.na_override("gross_margin", sic, True) is None, sic
    assert Q.na_override("gross_margin", "3674", False) == "no_revenue_in_history"
    assert Q.na_override("sbc_burden", "3674", True) is None            # absent SBC is UNKNOWN
    assert Q.na_override("cash_conversion", "2834", False) is None      # not revenue-denominated


def test_missing_input_is_unknown_not_partial():
    have = {"num": [], "den": [o("Revenues", "2025-01-01", "2025-12-31")]}
    st = Q.factor_state(None, have, ASOF, "3674", True, "gross_margin")
    assert st["cur"][0] == "UNKNOWN" and "missing num" in st["cur"][1]


def test_ratio_legs_different_filings_is_partial():
    num = [o("GrossProfit", "2026-01-01", "2026-09-30", acc="Q3", filed="2026-11-01")]
    den = [o("Revenues", "2026-01-01", "2026-09-30", acc="QX", filed="2026-11-01")]
    have = {"num": num, "den": den}
    st = Q.factor_state(None, have, ASOF, "3674", True, "gross_margin")
    assert st["cur"][0] == "PARTIAL" and any("same filing" in r for r in st["cur"][1])


def test_storage_strings_carry_both_units_and_time():
    s = Q.fmt_sizes(803_100_000)
    assert "803.1 MB" in s and "765.9 MiB" in s and s.endswith("Z") and "@ " in s


def test_usd_entries_reads_unit_from_dict_key():
    facts = {"us-gaap": {"Assets": {"units": {"USD": [
        {"end": "2025-12-31", "val": 1, "accn": "A", "filed": "2026-02-01"}],
        "shares": [{"end": "2025-12-31", "val": 2}]}}}}
    assert len(Q.usd_entries(facts, "Assets")) == 1
    assert Q.usd_entries(facts, "Nope") == []


def test_db_dates_and_sec_strings_mix_without_error():
    from datetime import date as D
    db = dict(period_start=D(2025, 1, 1), period_end=D(2025, 12, 31), accession="A", filed_at=D(2026, 2, 1))
    sec = dict(period_start="2024-01-01", period_end="2024-12-31", accession="B", filed_at="2025-02-01")
    obs = [Q.norm_obs(db), Q.norm_obs(sec)]
    assert Q.annual_points(obs) == ["2024-12-31", "2025-12-31"]
    assert Q.ttm_derivable(obs) in (True, False, "annual_only")


def test_instant_facts_count_on_fiscal_year_ends():
    flow = [o("Revenues", f"{y}-01-01", f"{y}-12-31") for y in range(2021, 2026)]
    inst = [dict(tag="Assets", period_start=None, period_end=f"{y}-12-31", accession="K",
                 filed_at="2026-02-01") for y in range(2021, 2026)]
    inst.append(dict(tag="Assets", period_start=None, period_end="2025-09-30", accession="Q",
                     filed_at="2025-11-01"))
    fy = set(Q.annual_points(flow))
    pts = Q.annual_points(inst, fy)
    assert len(pts) == 5 and "2025-09-30" not in pts      # quarter end is not annual
    have = {"num": flow, "den": flow, "assets": inst}
    st = Q.factor_state(None, have, ASOF, "3674", True, "capital_efficiency")
    assert st["5y"][0] == "AVAILABLE"
    assert Q.annual_points(inst) == []                    # without FY ends: no guess


def test_debt_hierarchy_completeness_downgrades_to_partial():
    assert Q.debt_complete(lambda t: t == "LongTermDebt")
    assert Q.debt_complete(lambda t: t in ("LongTermDebtNoncurrent", "DebtCurrent"))
    assert not Q.debt_complete(lambda t: t == "LongTermDebtNoncurrent")   # current part missing
    assert not Q.debt_complete(lambda t: False)
    st = {"cur": ("AVAILABLE", [], 5), "3y": ("UNKNOWN", ["x"], 0)}
    out = Q.apply_debt_rule(st, False)
    assert out["cur"][0] == "PARTIAL" and "debt incomplete" in out["cur"][1][-1]
    assert out["3y"][0] == "UNKNOWN"                                      # never upgraded
    assert Q.apply_debt_rule(st, True)["cur"][0] == "AVAILABLE"


def test_defined_accruals_does_not_need_receivables_inventory_payables():
    spec = dict(Q.FACTORS["accruals_def"])
    assert set(spec) == {"ni", "cfo", "assets"}
    assert "capex" not in dict(Q.FACTORS["cfo_conversion_def"])
    roles = dict(Q.FACTORS["capital_eff_ic_def"])
    assert {"equity", "cash", "debt", "den"} == set(roles) and "assets" not in roles
