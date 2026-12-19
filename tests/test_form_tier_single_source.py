"""Locks the form-precedence rule across every selector that implements it.
Passes today against the duplicated implementations; keeps passing once they
import asymx.forms instead. A drift in any one of them fails here.
"""
import os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import forms, pit
from asymx.engines import basis as B
from asymx.engines import survival_rules as SR

CANONICAL = [
    ("10-K", 1), ("10-K/A", 1), ("10-KT", 1), ("10-KT/A", 1),
    ("10-Q", 1), ("10-Q/A", 1), ("10-QT", 1), ("10-QT/A", 1),
    ("8-K", 2), ("8-K/A", 2),
    ("DEF 14A", 3), ("DEFA14A", 3), ("S-3", 3), ("424B4", 3),
    ("", 3), (None, 3),
    ("  10-Q  ", 1), ("10-K/A ", 1),
]


@pytest.mark.parametrize("form,expected", CANONICAL)
def test_all_implementations_agree(form, expected):
    row = {"form": form}
    assert forms.form_tier(form) == expected
    assert forms.form_tier(row) == expected
    assert pit.form_tier(row) == expected
    assert B.form_tier(row) == expected
    assert SR.form_tier(form) == expected
    assert SR.form_tier(row) == expected


def test_tier_sets_identical():
    assert forms.TIER1_FORMS == pit.TIER1_FORMS == B.TIER1_FORMS
    assert forms.TIER2_FORMS == pit.TIER2_FORMS == B.TIER2_FORMS
    assert not (forms.TIER1_FORMS & forms.TIER2_FORMS)


def test_missing_form_is_lowest_tier():
    # A reader that forgets to select `form` must not silently promote rows.
    assert forms.form_tier({}) == 3
    assert pit.form_tier({}) == 3
    assert B.form_tier({}) == 3


def test_case_is_not_folded_documented_limitation():
    # Deliberate: no implementation folds case. If this ever changes, change all.
    assert forms.form_tier("10-k") == 3
    assert pit.form_tier({"form": "10-k"}) == 3
    assert B.form_tier({"form": "10-k"}) == 3


def test_all_selectors_share_one_function():
    assert pit.form_tier is forms.form_tier
    assert B.form_tier is forms.form_tier
    assert SR.form_tier is forms.form_tier


def test_no_case_folding_anywhere():
    for fn in (forms.form_tier, pit.form_tier, B.form_tier, SR.form_tier):
        assert fn({"form": "10-k"}) == 3
