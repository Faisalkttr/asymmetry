"""Form precedence: a proxy must never outrank a periodic report (17 Dec 2026).
Real cases: JAKK 0001185185-26-001465 and HPK 0001437749-26-014193, both DEF 14A,
both re-tagging NetIncomeLoss at ~1000x the 10-K figure for the same fiscal year.
"""
import os, sys, json, random
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.engines import survival_rules as R

ASOF = "2026-12-17"
NI = "NetIncomeLoss"


def dur(v, start, end, filed, acc, form):
    return dict(tag=NI, unit="USD", value=v, period_start=start, period_end=end,
                filed_at=filed, accession=acc, dimension_key="", form=form)


def jakk_rows():
    return [dur(9_871_000, "2025-01-01", "2025-12-31", "2026-03-02", "K", "10-K"),
            dur(9_871_000_000, "2025-01-01", "2025-12-31", "2026-04-22", "P", "DEF 14A"),
            dur(31_482_000, "2026-01-01", "2026-09-30", "2026-10-27", "Q3", "10-Q"),
            dur(15_191_000, "2025-01-01", "2025-09-30", "2026-10-27", "Q3", "10-Q")]


def test_def14a_never_displaces_the_10k_annual():
    o, why, parts = R.FactSet(jakk_rows(), ASOF).ttm(NI)
    assert why is None
    assert parts[0].accession == "K" and parts[0].form == "10-K"
    assert float(o.value) == 26_162_000.0        # 9,871,000 + 31,482,000 - 15,191,000


def test_proxy_used_when_it_is_the_only_source():
    rows = [r for r in jakk_rows() if r["form"] != "10-K"]
    o, why, parts = R.FactSet(rows, ASOF).ttm(NI)
    assert why is None and parts[0].accession == "P"


def test_amendment_still_wins_within_tier1():
    rows = jakk_rows() + [dur(9_900_000, "2025-01-01", "2025-12-31",
                            "2026-05-01", "KA", "10-K/A")]
    o, why, parts = R.FactSet(rows, ASOF).ttm(NI)
    assert parts[0].accession == "KA"


def test_8k_beats_proxy_but_loses_to_10q():
    base = [dur(100, "2026-01-01", "2026-09-30", "2026-11-20", "P", "DEF 14A"),
            dur(200, "2026-01-01", "2026-09-30", "2026-10-25", "E", "8-K")]
    f = R.FactSet(base, ASOF)
    assert max(f._obs, key=lambda o: o.filed_at).accession == "E"
    f2 = R.FactSet(base + [dur(300, "2026-01-01", "2026-09-30", "2026-11-05", "Q", "10-Q")], ASOF)
    assert f2._obs[0].accession == "Q"


def test_formless_rows_behave_as_before():
    rows = [{k: v for k, v in r.items() if k != "form"} for r in jakk_rows()]
    o, why, parts = R.FactSet(rows, ASOF).ttm(NI)
    assert parts[0].accession == "P"      # all tier 3 -> latest filing wins, as pre-amendment


def test_shuffle_invariance_with_forms():
    rows = jakk_rows()
    ref = json.dumps([o.accession for o in sorted(R.FactSet(rows, ASOF)._obs,
                                                  key=lambda o: (o.tag, o.period_end))])
    rng = random.Random(17)
    for _ in range(40):
        s = rows[:]
        rng.shuffle(s)
        got = json.dumps([o.accession for o in sorted(R.FactSet(s, ASOF)._obs,
                                                      key=lambda o: (o.tag, o.period_end))])
        assert got == ref
