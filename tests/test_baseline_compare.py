import copy, os, sys
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import baseline_compare as BC

BASE = BC.load(os.path.join(os.path.dirname(__file__), "baseline_2026-12-17.json"))
Q_ORDER = BASE["quality"]["states_order"]
S_ORDER = BASE["survival"]["states_order"]


def qcur(shift=None):
    cur = {f: dict(zip(Q_ORDER, v)) for f, v in BASE["quality"]["factors"].items()}
    for f, d in (shift or {}).items():
        for k, dv in d.items():
            cur[f][k] += dv
    return cur


def scur(shift=None):
    cur = {f: Counter(dict(zip(S_ORDER, v))) for f, v in BASE["survival"]["factors"].items()}
    for f, d in (shift or {}).items():
        for k, dv in d.items():
            cur[f][k] += dv
    return cur


B0 = (BASE["quality"]["basis_guard"]["companies_with_discontinuity"],
      BASE["quality"]["basis_guard"]["discontinuous_economic_keys"])


def verdicts(rows):
    return {n: v for n, v, _ in rows}


def test_run_identical_to_baseline_surfaces_no_effect_for_registered_changes():
    """Registered fixes with zero observable effect may mean the fixes never took effect."""
    q = verdicts(BC.compare_quality(qcur(), B0, BASE, 500))
    assert q["registered:r3_lineage"] == q["registered:decision_a"] == "NO_EFFECT"
    s = verdicts(BC.compare_survival(scur(), BASE, 500))
    assert s["Dilution"] == s["Post-filing"] == s["Financing"] == "PRE_EXISTING"
    assert s["registered:evaluator_fix"] == "NO_EFFECT"
    assert BC.render("survival", BC.compare_survival(scur(), BASE, 500), BASE)[1]       # exits 3


def test_cleared_deficits_are_an_effect_and_pass_the_registered_check():
    cur = scur({"Dilution": {"UNKNOWN": 1}, "Post-filing": {"UNKNOWN": 2}, "Financing": {"UNKNOWN": 2}})
    s = verdicts(BC.compare_survival(cur, BASE, 500))
    assert s["Dilution"] == s["Post-filing"] == s["Financing"] == "DEFICIT_CLEARED"
    assert "registered:evaluator_fix" not in s


def test_basis_companies_and_keys_must_agree():
    # companies fall but keys unchanged: impossible from one registry
    v = verdicts(BC.compare_quality(qcur(), (B0[0] - 1, B0[1]), BASE, 500))
    assert v["basis coupling"] == "INVESTIGATE"
    # more companies than keys moved
    v = verdicts(BC.compare_quality(qcur(), (B0[0] - 5, B0[1] - 2), BASE, 500))
    assert v["basis coupling"] == "INVESTIGATE"
    # consistent fall
    v = verdicts(BC.compare_quality(qcur(), (B0[0] - 2, B0[1] - 7), BASE, 500))
    assert "basis coupling" not in v
    # opposite signs
    v = verdicts(BC.compare_quality(qcur(), (B0[0] + 1, B0[1] - 1), BASE, 500))
    assert v["basis coupling"] == "INVESTIGATE"


def test_fall_only_rule_is_bound_to_the_registered_change():
    retired = copy.deepcopy(BASE)
    retired["pre_registered_expected_moves"] = [m for m in retired["pre_registered_expected_moves"]
                                                if m["id"] != "decision_a"]
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 2, B0[1] + 5), retired, 500))
    assert up["basis companies"] == "INVESTIGATE"            # a legitimate new entry, not a regression
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 2, B0[1] + 5), BASE, 500))
    assert up["basis companies"] == "REGRESSION"             # while decision_a constrains it


def test_unknown_falling_is_expected_move_not_a_silent_pass():
    q = verdicts(BC.compare_quality(qcur({"accruals": {"UNKNOWN": -5, "AVAILABLE": 5}}), B0, BASE, 500))
    assert q["accruals"] == "EXPECTED_MOVE"
    assert "registered:r3_lineage" not in q                  # accruals is a touched row


def test_wrong_direction_quality_move_is_a_regression():
    q = verdicts(BC.compare_quality(qcur({"cfo_conversion": {"UNKNOWN": 4, "AVAILABLE": -4}}), B0, BASE, 500))
    assert q["cfo_conversion"] == "REGRESSION"


def test_not_applicable_or_sum_change_is_a_regression():
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"NOT_APPLICABLE": 1, "UNKNOWN": -1}}), B0, BASE, 500))
    assert q["sbc_cfo"] == "REGRESSION"
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"AVAILABLE": -1}}), B0, BASE, 500))
    assert q["sbc_cfo"] == "REGRESSION"


def test_basis_counts_may_only_fall():
    down = verdicts(BC.compare_quality(qcur(), (B0[0] - 10, B0[1] - 30), BASE, 500))
    assert down["basis companies"] == down["basis keys"] == "EXPECTED_MOVE"
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 1, B0[1] + 1), BASE, 500))
    assert up["basis companies"] == "REGRESSION"


def test_survival_deficit_cleared_and_unexplained_move():
    cur = scur({"Dilution": {"UNKNOWN": 1}})
    s = verdicts(BC.compare_survival(cur, BASE, 500))
    assert s["Dilution"] == "DEFICIT_CLEARED"
    s = verdicts(BC.compare_survival(scur({"Runway (Op)": {"UNKNOWN": -1, "CLEARED": 1}}), BASE, 500))
    assert s["Runway (Op)"] == "INVESTIGATE"
    s = verdicts(BC.compare_survival(scur({"Dilution": {"UNKNOWN": -1}}), BASE, 500))
    assert s["Dilution"] == "INVESTIGATE"           # worse than the known deficit: not "pre-existing"


def test_render_fails_on_investigate_or_regression():
    text, bad = BC.render("quality", BC.compare_quality(
        qcur({"cfo_conversion": {"UNKNOWN": 4, "AVAILABLE": -4}}), B0, BASE, 500))
    assert bad and "REGRESSION" in text and "FAIL" in text


def test_pre_registered_moves_are_listed_and_not_predicted():
    assert any(m["tickers"] == ["AMSC"] for m in BASE["pre_registered_expected_moves"])
    text, _ = BC.render("quality", BC.compare_quality(qcur(), B0, BASE, 500), BASE)
    assert "PRE-REGISTERED" in text and "R3 fiscal-lineage guard" in text
    # the baseline must carry no predicted basis-count drop
    assert BASE["quality"]["basis_guard"]["discontinuous_economic_keys"] == 1287


def test_report_scale_block_does_not_claim_period_matched_scale():
    s = open(os.path.join(os.path.dirname(__file__), "..", "jobs", "measure_quality_tier1.py")).read()
    assert "D6" in s and "NOT yet implemented" in s
