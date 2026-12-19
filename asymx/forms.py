"""Single source of truth for SEC form precedence.

pit.select_asof, survival_rules.FactSet and basis.scan must all rank forms
identically: a periodic report outranks an 8-K, which outranks everything else
(DEF 14A proxies, S-3, 424B4, ...). Within a tier, latest filing wins.

Three copies of this rule existed. This module is the one they should import.
Semantics are byte-identical to the existing pit/basis implementations:
strip() only, NO case folding. SEC form strings in companyfacts are canonical
upper-case; if we ever want case tolerance it must be added to all callers at
once, with a test, not silently here.
"""
from __future__ import annotations

TIER1_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A",
                         "10-Q", "10-Q/A", "10-QT", "10-QT/A"})
TIER2_FORMS = frozenset({"8-K", "8-K/A"})


def form_tier(form):
    """Accepts a form string or a row dict carrying a 'form' key.
    1 = periodic report, 2 = 8-K, 3 = everything else (incl. missing form)."""
    if isinstance(form, dict):
        form = form.get("form")
    f = str(form or "").strip()
    if f in TIER1_FORMS:
        return 1
    if f in TIER2_FORMS:
        return 2
    return 3
