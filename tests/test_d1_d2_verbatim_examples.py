"""Developer's own D1/D2 examples, verbatim, with M = $5,000,000 (reviewer list 20 Dec)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import basis as B

M = 5_000_000
CASES = [
    ("1 ratio and size",          (1_000_000, 20_000_000), B.FLAG_CHANGE, True),
    ("2 within tolerance",        (4_900_000, 5_100_000),  None,          False),
    ("3 zero to material",        (0, 20_000_000),         B.FLAG_ZERO,   True),
    ("4 difference limb",         (50_000, 5_100_000),     B.FLAG_CHANGE, True),
    ("5 smaller-side limb",       (5_000_000, 7_500_000),  B.FLAG_CHANGE, True),
    ("neg both negative",         (-1_000_000, -20_000_000), B.FLAG_CHANGE, True),
]


def test_five_examples_and_negative_pair():
    for name, (a, b), kind, blocking in CASES:
        k, _, blk = B.compare(a, b, M)
        assert (k, blk) == (kind, blocking), name


def test_small_negative_pair_warns_without_blocking():
    k, _, blk = B.compare(-4_000, 2_000)         # default materiality ($100k)
    assert (k, blk) == (B.FLAG_WARNING_SUB_MATERIAL, False)
    k2, _, blk2 = B.compare(-4_000, -2_000)
    assert k2 == B.FLAG_WARNING_SUB_MATERIAL and blk2 is False


def test_d2_safeguards_literally():
    assert B.compare(500, 800)[2] is False and B.compare(500, 800)[0] is None
    k, _, blk = B.compare(500, 5_000_000)
    assert blk is True and k == B.FLAG_ZERO
