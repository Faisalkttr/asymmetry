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


# The 17 Dec registered changes only (fall-only semantics), i.e. the baseline WITHOUT the v1.2 bundle.
BASE_A = copy.deepcopy(BASE)
BASE_A["pre_registered_expected_moves"] = [m for m in BASE["pre_registered_expected_moves"]
                                           if m["id"] in ("r3_lineage", "decision_a", "evaluator_fix")]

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
    assert BC.render("survival", BC.compare_survival(scur(), BASE, 500), BASE)[1] == 3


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
    retired = copy.deepcopy(BASE_A)
    retired["pre_registered_expected_moves"] = [m for m in retired["pre_registered_expected_moves"]
                                                if m["id"] != "decision_a"]
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 2, B0[1] + 5), retired, 500))
    assert up["basis companies"] == "INVESTIGATE"            # a legitimate new entry, not a regression
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 2, B0[1] + 5), BASE_A, 500))
    assert up["basis companies"] == "REGRESSION"             # while decision_a constrains it


def test_unknown_falling_is_expected_move_not_a_silent_pass():
    q = verdicts(BC.compare_quality(qcur({"accruals": {"UNKNOWN": -5, "AVAILABLE": 5}}), B0, BASE_A, 500))
    assert q["accruals"] == "EXPECTED_MOVE"
    assert "registered:r3_lineage" not in q                  # accruals is a touched row


def test_wrong_direction_quality_move_is_a_regression():
    q = verdicts(BC.compare_quality(qcur({"cfo_conversion": {"UNKNOWN": 4, "AVAILABLE": -4}}), B0, BASE_A, 500))
    assert q["cfo_conversion"] == "REGRESSION"


def test_not_applicable_or_sum_change_is_a_regression():
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"NOT_APPLICABLE": 1, "UNKNOWN": -1}}), B0, BASE_A, 500))
    assert q["sbc_cfo"] == "REGRESSION"
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"AVAILABLE": -1}}), B0, BASE_A, 500))
    assert q["sbc_cfo"] == "REGRESSION"


def test_basis_counts_may_only_fall():
    down = verdicts(BC.compare_quality(qcur(), (B0[0] - 10, B0[1] - 30), BASE_A, 500))
    assert down["basis companies"] == down["basis keys"] == "EXPECTED_MOVE"
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 1, B0[1] + 1), BASE_A, 500))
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
        qcur({"cfo_conversion": {"UNKNOWN": 4, "AVAILABLE": -4}}), B0, BASE_A, 500))
    assert bad == 3 and "REGRESSION" in text and "EXIT 3" in text


def test_pre_registered_moves_are_listed_and_not_predicted():
    assert any(m["tickers"] == ["AMSC"] for m in BASE["pre_registered_expected_moves"])
    text, _ = BC.render("quality", BC.compare_quality(qcur(), B0, BASE, 500), BASE)
    assert "PRE-REGISTERED" in text and "R3 fiscal-lineage guard" in text
    # the baseline must carry no predicted basis-count drop
    assert BASE["quality"]["basis_guard"]["discontinuous_economic_keys"] == 1287


def test_report_scale_block_states_d6_status_and_tallies_basis():
    s = open(os.path.join(os.path.dirname(__file__), "..", "jobs", "measure_quality_tier1.py")).read()
    assert "D6, IMPLEMENTED" in s and "NOT yet implemented" not in s
    assert "MATERIALITY_SCALE_UNVERIFIED" in s and "scale basis across flagged keys" in s


def test_exit_code_contract():
    allowed = {"accruals": {"UNKNOWN": -2, "AVAILABLE": 2}}
    cleared = {"Dilution": {"UNKNOWN": 1}, "Post-filing": {"UNKNOWN": 2}, "Financing": {"UNKNOWN": 2}}
    q = BC.compare_quality(qcur(allowed), (B0[0] - 1, B0[1] - 4), BASE, 500)
    s = BC.compare_survival(scur(cleared), BASE, 500)
    assert BC.exit_code(q) == 2 and BC.exit_code(s) == 2          # clean, NOT certified
    assert BC.render("quality", q, BASE)[1] == 2
    assert "CLEAN BUT NOT CERTIFIED" in BC.render("quality", q, BASE)[0]
    assert BC.exit_code(BC.compare_quality(qcur(), B0, BASE, 500)) == 3    # NO_EFFECT blocks
    only_same = [("a", "SAME", "")]
    assert BC.exit_code(only_same) == 0


FACTS_ = ["accruals", "cfo_conversion"]
BASE_ST = {"JAKK": {"accruals": "AVAILABLE", "cfo_conversion": "UNKNOWN"},
           "AMSC": {"accruals": "UNKNOWN", "cfo_conversion": "UNKNOWN"}}
CUR_ST = {"JAKK": {"accruals": "AVAILABLE", "cfo_conversion": "AVAILABLE"},
          "AMSC": {"accruals": "AVAILABLE", "cfo_conversion": "UNKNOWN"}}


def test_explanation_naming_a_company_whose_baseline_cannot_explain_it_is_rejected():
    claim = dict(ticker="JAKK", factor="accruals", **{"from": "UNKNOWN"}, to="AVAILABLE", reason="JAKK proxy fix")
    rows, summ = BC.validate_explanations([claim], BASE_ST, CUR_ST, FACTS_)
    assert rows[0][1] == "REJECTED" and "baseline accruals is AVAILABLE" in rows[0][2]


def test_valid_explanation_is_accepted_and_unexplained_rows_are_listed():
    good = dict(ticker="AMSC", factor="accruals", **{"from": "UNKNOWN"}, to="AVAILABLE", reason="R3 lineage guard")
    rows, summ = BC.validate_explanations([good], BASE_ST, CUR_ST, FACTS_)
    assert rows[0][1] == "ACCEPTED"
    assert summ["moved"] == 2 and summ["explained"] == 1 and summ["unexplained"] == [("JAKK", "cfo_conversion")]


def test_claim_about_a_missing_company_or_wrong_target_is_rejected():
    c1 = dict(ticker="ZZZZ", factor="accruals", **{"from": "UNKNOWN"}, to="AVAILABLE", reason="x")
    c2 = dict(ticker="AMSC", factor="accruals", **{"from": "UNKNOWN"}, to="PARTIAL", reason="x")
    rows, _ = BC.validate_explanations([c1, c2], BASE_ST, CUR_ST, FACTS_)
    assert [r[1] for r in rows] == ["REJECTED", "REJECTED"]


def test_unvalidated_explanations_are_stated_not_implied():
    assert "NOT VALIDATED" in BC.render_explanations([], {}, validated=False)


# ---- v1.2 bundle: D1, D6, D10 registered as direction-agnostic changes --------------------
def test_v12_bundle_is_registered_with_ids_and_watch_sets():
    ids = {m["id"]: m for m in BASE["pre_registered_expected_moves"]}
    for i in ("d1_combined_rule", "d6_period_scale", "d10_scale_unverified"):
        assert ids[i]["direction"] == "agnostic" and ids[i]["engine"] == "quality" and ids[i]["touches"]
    assert set(ids["d10_scale_unverified"]["touches"]) == set(BASE["quality"]["factors"])


def test_d1_can_raise_basis_counts_without_being_a_regression():
    up = verdicts(BC.compare_quality(qcur(), (B0[0] + 3, B0[1] + 9), BASE, 500))
    assert up["basis companies"] == up["basis keys"] == "EXPECTED_MOVE"
    assert "basis coupling" not in up
    dn = verdicts(BC.compare_quality(qcur(), (B0[0] - 3, B0[1] - 9), BASE, 500))
    assert dn["basis companies"] == "EXPECTED_MOVE"


def test_unknown_may_rise_where_d1_or_d6_permit_but_integrity_is_still_enforced():
    q = verdicts(BC.compare_quality(qcur({"cfo_conversion": {"UNKNOWN": 4, "AVAILABLE": -4}}), B0, BASE, 500))
    assert q["cfo_conversion"] == "EXPECTED_MOVE"            # more blocking is an intended effect
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"NOT_APPLICABLE": 1, "UNKNOWN": -1}}), B0, BASE, 500))
    assert q["sbc_cfo"] == "REGRESSION"                      # NOT_APPLICABLE still frozen
    q = verdicts(BC.compare_quality(qcur({"sbc_cfo": {"AVAILABLE": -1}}), B0, BASE, 500))
    assert q["sbc_cfo"] == "REGRESSION"                      # row sum still enforced


def test_d10_available_to_partial_is_expected_and_unmoved_bundle_is_no_effect():
    q = verdicts(BC.compare_quality(qcur({"accruals": {"AVAILABLE": -6, "PARTIAL": 6}}), B0, BASE, 500))
    assert q["accruals"] == "EXPECTED_MOVE"
    same = verdicts(BC.compare_quality(qcur(), B0, BASE, 500))
    assert same["registered:d1_combined_rule"] == same["registered:d6_period_scale"] == "NO_EFFECT"
    assert same["registered:d10_scale_unverified"] == "NO_EFFECT"


def test_bundle_does_not_license_a_move_on_survival():
    s = verdicts(BC.compare_survival(scur({"Runway (Op)": {"UNKNOWN": -1, "CLEARED": 1}}), BASE, 500))
    assert s["Runway (Op)"] == "INVESTIGATE"
