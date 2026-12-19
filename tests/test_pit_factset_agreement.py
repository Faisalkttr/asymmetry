"""Item 4: pit.select_asof and survival_rules.FactSet must choose the same winner.

They are NOT identical selectors and must not be asserted as such:
  * FactSet drops dimensioned rows; select_asof keys them separately.
  * FactSet applies FUTURE_DATE_TOLERANCE_DAYS; select_asof does not.
  * select_asof drops duration-without-start for tags outside INSTANT_TAGS.
  * select_asof keys include taxonomy; FactSet keys do not.
What MUST agree is the form-precedence winner rule on the same candidate set.
"""
import os, sys, random
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx import pit
from asymx.engines import survival_rules as R

ASOF = "2026-12-18"
NI = "NetIncomeLoss"
CASH = "CashAndCashEquivalentsAtCarryingValue"
Y1 = "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths"


def row(tag, v, filed, acc, form, start="2025-01-01", end="2025-12-31",
        rid=None, dim="", taxonomy="us-gaap", unit="USD"):
    r = dict(cik="1009829", taxonomy=taxonomy, tag=tag, unit=unit, value=v,
             period_start=start, period_end=end, filed_at=filed, accession=acc,
             dimension_key=dim, form=form)
    if rid is not None:
        r["raw_fact_id"] = rid
    return r


def instant(tag, v, filed, acc, form, end="2025-12-31", rid=None):
    return row(tag, v, filed, acc, form, start=None, end=end, rid=rid)


def candidates(rows):
    """Pre-filter so BOTH selectors see the same admissible set."""
    out = []
    for i, r in enumerate(rows, 1):
        if r.get("dimension_key"):
            continue
        if not r.get("filed_at") or str(r["filed_at"]) > ASOF:
            continue
        if r.get("period_start") is None and r["tag"] not in pit.INSTANT_TAGS:
            continue
        r = dict(r)
        r.setdefault("raw_fact_id", i)
        out.append(r)
    return out


def norm_key(tag, unit, start, end):
    return (tag, unit, "" if start is None else str(start), str(end))


def pit_winners(rows):
    selected, _ = pit.select_asof(candidates(rows), ASOF)
    out = {}
    for k, o in selected.items():
        # economic_key order: taxonomy, tag, unit, period_start, period_end, dimension_key
        out[norm_key(k[1], k[2], k[3], k[4])] = o["accession"]
    return out


def factset_winners(rows):
    fs = R.FactSet(candidates(rows), ASOF)
    return {norm_key(o.tag, o.unit, o.period_start, o.period_end): o.accession
            for o in fs._obs}


def assert_agree(rows):
    a, b = pit_winners(rows), factset_winners(rows)
    assert a == b, {"pit": a, "factset": b}
    return a


# ---- the winner rule must agree ------------------------------------------
def test_later_proxy_does_not_displace_10k():
    rows = [row(NI, 9_871_000, "2026-03-02", "K", "10-K"),
            row(NI, 9_871_000_000, "2026-04-22", "P", "DEF 14A")]
    assert assert_agree(rows)[norm_key(NI, "USD", "2025-01-01", "2025-12-31")] == "K"


def test_amendment_wins_within_tier1():
    rows = [row(NI, 100, "2026-03-02", "K", "10-K"),
            row(NI, 101, "2026-05-01", "KA", "10-K/A")]
    assert list(assert_agree(rows).values()) == ["KA"]


def test_8k_beats_proxy_but_loses_to_10q():
    rows = [row(NI, 1, "2026-11-20", "P", "DEF 14A"),
            row(NI, 2, "2026-10-25", "E", "8-K")]
    assert list(assert_agree(rows).values()) == ["E"]
    rows.append(row(NI, 3, "2026-11-05", "Q", "10-Q"))
    assert list(assert_agree(rows).values()) == ["Q"]


def test_earliest_periodic_report_beats_every_later_lower_tier():
    rows = [row(NI, 10, "2026-02-01", "Q", "10-Q"),
            row(NI, 20, "2026-06-01", "E", "8-K"),
            row(NI, 30, "2026-09-01", "P", "DEF 14A")]
    assert list(assert_agree(rows).values()) == ["Q"]


def test_formless_rows_tie_at_tier3_and_latest_wins():
    rows = [row(NI, 1, "2026-03-01", "A", ""),
            row(NI, 2, "2026-05-01", "B", None)]
    assert list(assert_agree(rows).values()) == ["B"]


def test_instants_and_multiple_keys_agree():
    rows = [instant(CASH, 500, "2026-03-02", "K", "10-K"),
            instant(CASH, 500_000, "2026-04-22", "P", "DEF 14A"),
            row(NI, 100, "2026-03-02", "K", "10-K"),
            row(NI, 100_000, "2026-04-22", "P", "DEF 14A")]
    w = assert_agree(rows)
    assert w[norm_key(CASH, "USD", None, "2025-12-31")] == "K"
    assert w[norm_key(NI, "USD", "2025-01-01", "2025-12-31")] == "K"


def test_both_shuffle_invariant_with_raw_fact_id():
    rows = [row(NI, 9_871_000, "2026-03-02", "K", "10-K"),
            row(NI, 9_871_000_000, "2026-04-22", "P", "DEF 14A"),
            row(NI, 5, "2026-03-02", "K", "10-K"),   # same filing+accession, other value
            instant(CASH, 500, "2026-03-02", "K", "10-K")]
    ref_p, ref_f = pit_winners(rows), factset_winners(rows)
    rng = random.Random(17)
    for _ in range(40):
        s = rows[:]
        rng.shuffle(s)
        assert pit_winners(s) == ref_p
        assert factset_winners(s) == ref_f


# ---- legitimate differences, pinned so they cannot drift silently ---------
def test_dimensioned_rows_factset_drops_pit_keys_separately():
    rows = [row(NI, 100, "2026-03-02", "K", "10-K"),
            row(NI, 40, "2026-03-02", "K", "10-K", dim="srt:ProductAxis=Foo")]
    fs = R.FactSet(rows, ASOF)
    assert len(fs._obs) == 1
    selected, _ = pit.select_asof(rows, ASOF)
    assert len(selected) == 2          # separate economic keys, by design


def test_future_dated_period_factset_drops_pit_keeps():
    bad = row(NI, 1, "2026-03-02", "K", "10-K", end="2034-12-31")
    assert R.FactSet([bad], ASOF)._obs == []
    selected, _ = pit.select_asof([bad], ASOF)
    assert len(selected) == 1          # pit has no future-date rule, by design


def test_debt_maturity_instant_survives_factset():
    # Survival's Debt 12m / 24m depend on these. Delegation to select_asof would
    # drop them if the tag is outside INSTANT_TAGS — the trap in item 4.
    o = instant(Y1, 1_000_000, "2026-03-02", "K", "10-K")
    fs = R.FactSet([o], ASOF)
    got, _ = fs.instant(Y1, "USD")
    assert got is not None and float(got.value) == 1_000_000.0
    selected, _ = pit.select_asof([o], ASOF)
    assert (len(selected) == 1) == (Y1 in pit.INSTANT_TAGS)


def test_pit_determinism_without_raw_fact_id():
    rows = [row(NI, 5, "2026-03-02", "K", "10-K"),
            row(NI, 9, "2026-03-02", "K", "10-K")]
    selected, _ = pit.select_asof(rows, ASOF)
    ref = [o["value"] for o in selected.values()]
    rng = random.Random(17)
    for _ in range(20):
        s = rows[:]
        rng.shuffle(s)
        sel, _ = pit.select_asof(s, ASOF)
        assert [o["value"] for o in sel.values()] == ref


def test_pit_tiebreak_agrees_with_factset_when_raw_fact_ids_present():
    r1 = dict(row(NI, 5, "2026-03-02", "K", "10-K"), raw_fact_id=2)
    r2 = dict(row(NI, 9, "2026-03-02", "K", "10-K"), raw_fact_id=1)   # lower id, higher value
    selected, _ = pit.select_asof([r1, r2], ASOF)
    fs = R.FactSet([r1, r2], ASOF)
    assert [o["value"] for o in selected.values()] == [o.value for o in fs._obs]
