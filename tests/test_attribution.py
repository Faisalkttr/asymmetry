"""D4: attribution taxonomy and evidence record."""
import os, sys, copy
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import attribution as A
from asymx.engines import basis as B
from asymx.engines import quality_rules as Q
from asymx.engines.survival_rules import FactSet
from tests.test_basis_guard import row, clean, FIXTURE_CIK


def good(**kw):
    a = copy.deepcopy(A.ATTRIBUTIONS[0])
    for k, v in kw.items():
        setattr(a, k, v)
    return a


def test_taxonomy_is_the_clients_six_values():
    assert set(A.CAUSES) == {"FILER_TAGGING", "OUR_EXTRACTION", "ACCOUNTING_CHANGE",
                             "PRESENTATION_CHANGE", "REPORTING_ENTITY_CHANGE", "UNDETERMINED"}


def test_registered_attributions_are_valid_and_unique():
    assert len(A.registry_by_key()) == len(A.ATTRIBUTIONS)


def test_every_registered_regression_test_really_exists():
    for a in A.ATTRIBUTIONS:
        assert A.regression_test_exists(a.regression_test_id), a.regression_test_id
    assert not A.regression_test_exists("tests/test_attribution.py::test_nope_missing")


def test_every_verified_discontinuity_and_segment_has_an_attribution():
    reg = A.registry_by_key()
    for (cik, tag, ps, pe), v in B.VERIFICATIONS.items():
        if v["status"] in A.VERIFIED_STATUSES:
            a = reg.get((cik, tag, ps, pe))
            assert a is not None, f"no attribution for verified {cik} {tag} {ps}..{pe}"
            assert a.verification_status == v["status"]
            if v.get("exclude_accessions"):
                assert a.excluded_observation["accession"] in v["exclude_accessions"]
    for cik in B.CONTINUITY_SEGMENTS:
        assert reg[(cik, "*", "", "")].causes[0] == A.REPORTING_ENTITY_CHANGE


@pytest.mark.parametrize("kw,msg", [
    (dict(causes=[]), "at least one cause"),
    (dict(causes=["BAD"]), "unknown cause"),
    (dict(causes=["FILER_TAGGING", "FILER_TAGGING"]), "duplicate"),
    (dict(causes=["FILER_TAGGING", "UNDETERMINED"]), "UNDETERMINED cannot be combined"),
    (dict(causes=["UNDETERMINED"]), "verified discontinuity cannot be UNDETERMINED"),
    (dict(causes=["PRESENTATION_CHANGE"]), "needs one of"),
    (dict(source_accessions=[]), "source accession"),
    (dict(evidence=" "), "evidence required"),
    (dict(corrective_action=""), "corrective action"),
    (dict(regression_test_id="somewhere"), "regression_test_id"),
    (dict(verification_status="MADE_UP"), "unknown verification status"),
])
def test_validation_rejects(kw, msg):
    with pytest.raises(A.AttributionError, match=msg):
        A.validate(good(**kw))


def test_multiple_named_causes_are_allowed():
    A.validate(good(verification_status="VERIFIED_RESTATEMENT",
                    causes=[A.ACCOUNTING_CHANGE, A.PRESENTATION_CHANGE], excluded_observation=None))


def test_unverified_can_only_be_undetermined():
    A.validate(good(verification_status="UNVERIFIED_DISCONTINUITY", causes=[A.UNDETERMINED],
                    excluded_observation=None))
    with pytest.raises(A.AttributionError, match="only carry UNDETERMINED"):
        A.validate(good(verification_status="UNVERIFIED_DISCONTINUITY",
                        causes=[A.FILER_TAGGING], excluded_observation=None))


def test_exclusion_must_be_one_observation_never_a_whole_accession():
    with pytest.raises(A.AttributionError, match="one observation"):
        A.validate(good(excluded_observation=dict(accession="0001185185-26-001667")))
    with pytest.raises(A.AttributionError, match="one of the source accessions"):
        A.validate(good(excluded_observation=dict(
            accession="other", concept="c", period_start="2025-01-01", period_end="2025-12-31")))


def test_unregistered_key_is_undetermined_never_guessed():
    assert A.causes_for("1", "Revenues", "2025-01-01", "2025-12-31") == [A.UNDETERMINED]
    assert A.causes_for("1009829", "RevenueFromContractWithCustomerExcludingAssessedTax",
                        "2025-01-01", "2025-12-31") == [A.FILER_TAGGING]
    assert A.causes_for("1567900", "NetIncomeLoss", "2025-01-01", "2025-12-31") == [
        A.REPORTING_ENTITY_CHANGE]


def test_jakk_fy2025_tagging_error_excludes_one_observation():
    """Only the mis-contexted observation in this key is dropped; the key's other filings, and
    every other key in the same accession, are untouched."""
    cik, tag = "1009829", "RevenueFromContractWithCustomerExcludingAssessedTax"
    ps, pe = "2025-01-01", "2025-12-31"
    k = lambda v, acc, filed, **o: dict(row(tag, v, ps, pe, filed, acc, cik=cik), form="10-K", **o)
    rows = [k(570_671_000, "0001185185-26-000723", "2026-02-27"),
            k(113_253_000, "0001185185-26-001667", "2026-05-12"),
            # same bad accession, different key (Q1 comparative): must still be seen
            dict(row(tag, 106_676_000, "2026-01-01", "2026-03-31", "2026-05-12",
                     "0001185185-26-001667", cik=cik), form="10-Q"),
            dict(row(tag, 300_000_000, "2026-01-01", "2026-03-31", "2026-05-13",
                     "0001185185-26-001999", cik=cik), form="10-Q")]
    reg = B.scan(rows, "2026-12-17")
    flagged = {(e.tag, e.period_start, e.period_end): e for e in reg.entries()}
    assert (tag, ps, pe) not in flagged or flagged[(tag, ps, pe)].status != B.UNVERIFIED
    q1 = flagged.get((tag, "2026-01-01", "2026-03-31"))
    assert q1 is not None and "0001185185-26-001667" in {p["accession_1"] for p in q1.pairs} | \
        {p["accession_2"] for p in q1.pairs}


def test_blackbox_is_a_single_cause_event():
    a = A.registry_by_key()[("1567900", "*", "", "")]
    assert a.causes == [A.REPORTING_ENTITY_CHANGE]


def test_gyre_cfo_entity_change_registered():
    reg = A.registry_by_key()
    a = reg[("1124105", "NetCashProvidedByUsedInOperatingActivities",
             "2025-01-01", "2025-09-30")]
    assert a.causes == [A.REPORTING_ENTITY_CHANGE]
    assert a.verification_status == "VERIFIED_ENTITY_CHANGE"
