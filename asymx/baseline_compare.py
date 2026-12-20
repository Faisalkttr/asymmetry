"""Compare a coverage run with the frozen baseline, so reconciliation is automatic.

Verdicts per row (never a bare PASS where a known defect or an unexplained move exists):
  SAME                identical to baseline
  EXPECTED_MOVE       moved in the direction the approved changes allow; still needs a
                      row-level explanation before acceptance (it is not a silent pass)
  PRE_EXISTING        survival row whose baseline already failed to sum to the target
                      (known evaluator defect); reported as such, never as PASS or as new
  DEFICIT_CLEARED     such a row now sums to the target
  INVESTIGATE         moved where no approved change explains it (client standing rule)
  REGRESSION          wrong direction, broken reconciliation, or NOT_APPLICABLE changed

Quality rules: UNKNOWN may only fall, AVAILABLE+PARTIAL may only rise, NOT_APPLICABLE and the
row sum must not change. Basis counts may only fall (Decision A, JAKK clear); a rise fails.
Registered changes (baseline["pre_registered_expected_moves"]) are checked in BOTH directions:
a registered change whose rows all stayed put emits NO_EFFECT (treated as INVESTIGATE: the fix may
not have taken effect, the 16:14 failure class). A registered change may instead PERMIT a row to move either way (`permits`, used by the v1.2 bundle
D1, D6, D10, whose effects are not fall-only); NOT_APPLICABLE and the row sum are still enforced.
A direction rule such as "basis counts only fall"
is bound to its registered change (`constrains`) and does not apply once that change is retired.
Basis companies and keys come from one registry, so their deltas must agree (same sign, and
|d companies| <= |d keys|), else INVESTIGATE.
Survival (untouched by Decision A): any cell move is INVESTIGATE (FactSet.ttm is shared, so the
AMSC guard may legitimately move a row; it still needs an explanation).
"""
import json

BAD = {"REGRESSION", "INVESTIGATE", "NO_EFFECT"}
QUIET = {"SAME", "PRE_EXISTING"}


def load(path):
    with open(path) as f:
        return json.load(f)


def _vec(counter, order):
    return [int(counter.get(s, 0)) for s in order]


def _no_effect(rows, baseline, engine):
    """A registered change none of whose rows moved did nothing observable: investigate."""
    verdicts = {n: v for n, v, _ in rows}
    extra = []
    for m in baseline.get("pre_registered_expected_moves", []):
        if m.get("engine") != engine or not m.get("touches"):
            continue
        if all(verdicts.get(t, "SAME") in QUIET for t in m["touches"]):
            extra.append((f"registered:{m['id']}", "NO_EFFECT",
                          f"none of {m['touches']} moved: the change may not have taken effect "
                          f"(or the run did not execute it); investigate before accepting"))
    return extra


def compare_quality(current, basis, baseline, n):
    """current: {factor: Counter/dict by state}; basis: (companies, keys)."""
    q = baseline["quality"]
    order = q["states_order"]
    ia, ip, iu, ina = (order.index(x) for x in ("AVAILABLE", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE"))
    out = []
    cons, perm = {}, {}
    for m in baseline.get("pre_registered_expected_moves", []):
        cons.update(m.get("constrains", {}))
        for k in (m.get("permits") or {}):
            perm.setdefault(k, []).append(m["id"])
    for f, base in q["factors"].items():
        cur = _vec(current.get(f, {}), order)
        if cur == base:
            out.append((f, "SAME", f"{cur}")); continue
        if sum(cur) != n:
            out.append((f, "REGRESSION", f"row sums to {sum(cur)}, target {n}: {cur}")); continue
        if cur[ina] != base[ina]:
            out.append((f, "REGRESSION", f"NOT_APPLICABLE moved {base[ina]} -> {cur[ina]}")); continue
        if f in perm:
            out.append((f, "EXPECTED_MOVE", f"{base} -> {cur} (registered, direction-agnostic: "
                                            f"{', '.join(perm[f])}; needs row-level explanation)")); continue
        if cur[iu] > base[iu] or (cur[ia] + cur[ip]) < (base[ia] + base[ip]):
            out.append((f, "REGRESSION", f"wrong direction: UNKNOWN {base[iu]}->{cur[iu]}, "
                                         f"A+P {base[ia]+base[ip]}->{cur[ia]+cur[ip]}")); continue
        out.append((f, "EXPECTED_MOVE", f"{base} -> {cur} (needs row-level explanation: see ROW-LEVEL EXPLANATIONS)"))
    bc, bk = q["basis_guard"]["companies_with_discontinuity"], q["basis_guard"]["discontinuous_economic_keys"]
    cc, ck = basis
    for name, b, c in (("basis companies", bc, cc), ("basis keys", bk, ck)):
        if c == b:
            out.append((name, "SAME", str(c)))
        elif name in perm:
            out.append((name, "EXPECTED_MOVE", f"{b} -> {c} (registered, direction-agnostic: "
                                               f"{', '.join(perm[name])}; both directions allowed)"))
        elif name in cons and c < b:
            out.append((name, "EXPECTED_MOVE", f"{b} -> {c} (registered: decision_a, fall only)"))
        elif name in cons:
            out.append((name, "REGRESSION", f"{b} -> {c}: rises are not allowed while decision_a constrains this row"))
        else:
            out.append((name, "INVESTIGATE", f"{b} -> {c}: no registered change explains a basis move"))
    dc, dk = cc - bc, ck - bk
    if (dc or dk) and ((dc > 0) != (dk > 0) or (dc < 0) != (dk < 0) or abs(dc) > abs(dk)):
        out.append(("basis coupling", "INVESTIGATE",
                    f"companies {dc:+d} and keys {dk:+d} disagree: both come from one registry "
                    f"(same sign, |d companies| <= |d keys|); possible counting defect"))
    out += _no_effect(out, baseline, "quality")
    return out


def compare_survival(current, baseline, n):
    """current: {factor: Counter/dict by status incl. optional SKIPPED/ERROR}."""
    s = baseline["survival"]
    order = s["states_order"]
    known = {k: v for k, v in s.get("known_defects", {}).items() if isinstance(v, dict)}
    out = []
    for f, base in s["factors"].items():
        cc = current.get(f, {})
        cur = _vec(cc, order)
        total = sum(cur) + int(cc.get("SKIPPED", 0)) + int(cc.get("ERROR", 0))
        if f in known:
            if total == n:
                out.append((f, "DEFICIT_CLEARED", f"now reconciles to {n}: {cur}")); continue
            if cur == base:
                out.append((f, "PRE_EXISTING", f"known defect: sums to {sum(cur)}, target {n} "
                                               f"(deficit {n - sum(cur)}); not a pass, not new")); continue
        if cur == base:
            out.append((f, "SAME", str(cur))); continue
        out.append((f, "INVESTIGATE", f"{base} -> {cur}: survival is untouched by Decision A; "
                                      f"explain by rows (shared FactSet.ttm fix may apply)"))
    out += _no_effect(out, baseline, "survival")
    return out


def exit_code(rows):
    """3 = blocked pending investigation; 2 = clean but NOT certified (moves or known defects
    remain, certification is a manual sign-off); 0 = nothing moved and nothing pending."""
    if any(r[1] in BAD for r in rows):
        return 3
    if any(r[1] not in ("SAME",) for r in rows):
        return 2
    return 0


def render(title, rows, baseline=None):
    lines = [f"=== BASELINE COMPARISON: {title} ==="]
    for name, verdict, detail in rows:
        lines.append(f"  {verdict:<16} {name}: {detail}")
    for m in (baseline or {}).get("pre_registered_expected_moves", []):
        if m.get("engine") != title:
            continue
        t = ",".join(m["tickers"]) or "run-time"
        lines.append(f"  PRE-REGISTERED   {m['reason']} [{t}]")
    code = exit_code(rows)
    exp = sum(1 for r in rows if r[1] in ("EXPECTED_MOVE", "DEFICIT_CLEARED"))
    pre = sum(1 for r in rows if r[1] == "PRE_EXISTING")
    if code == 3:
        lines.append(f"  -> EXIT 3 BLOCKED: {sum(1 for r in rows if r[1] in BAD)} row(s) need investigation")
    elif code == 2:
        lines.append(f"  -> EXIT 2 CLEAN BUT NOT CERTIFIED: {exp} moved row(s) need a row-level "
                     f"explanation, {pre} known pre-existing defect(s) remain. 0 is not given until "
                     f"nothing moved and nothing is pending; certification is a manual sign-off.")
    else:
        lines.append("  -> EXIT 0: identical to baseline, nothing pending")
    return "\n".join(lines), code


# ---- row-level explanation validation (needs per-company states from both runs) ----
def load_states(csv_path, factors):
    """{ticker: {factor: state}} from a quality_tier1_by_company.csv."""
    import csv
    out = {}
    with open(csv_path, newline="") as fh:
        for r in csv.DictReader(fh):
            out[r["ticker"]] = {f: r.get(f"{f}_state") for f in factors}
    return out


def states_from_results(results, factors):
    return {t: {f: r[f]["state"] for f in factors} for t, r in results.items()}


def validate_explanations(claims, base, cur, factors):
    """Each claim {ticker, factor, from, to, reason} is ACCEPTED only if the named company's
    baseline state equals `from` and its current state equals `to`. Moved company-factor rows
    that no accepted claim covers are UNEXPLAINED. Returns (rows, summary)."""
    out, covered = [], set()
    for c in claims:
        t, f = c.get("ticker"), c.get("factor")
        b = base.get(t, {}).get(f)
        n = cur.get(t, {}).get(f)
        if b is None or n is None:
            out.append((f"{t}/{f}", "REJECTED", "ticker or factor absent from the baseline or current run"))
        elif b != c.get("from"):
            out.append((f"{t}/{f}", "REJECTED",
                        f"claims {c.get('from')} -> {c.get('to')} ({c.get('reason')}), but {t}'s baseline "
                        f"{f} is {b}: it cannot explain this move"))
        elif n != c.get("to"):
            out.append((f"{t}/{f}", "REJECTED", f"claims -> {c.get('to')}, but the current state is {n}"))
        else:
            out.append((f"{t}/{f}", "ACCEPTED", f"{b} -> {n} ({c.get('reason')})"))
            covered.add((t, f))
    moved = {(t, f) for t in cur for f in factors
             if t in base and base[t].get(f) != cur[t].get(f)}
    unexplained = sorted(moved - covered)
    return out, dict(moved=len(moved), explained=len(moved & covered), unexplained=unexplained)


def render_explanations(rows, summary, validated=True):
    if not validated:
        return ("=== ROW-LEVEL EXPLANATIONS ===\n  NOT VALIDATED: no per-company baseline CSV supplied "
                "(set BASELINE_BY_COMPANY), so moves cannot be tied to named companies.")
    lines = ["=== ROW-LEVEL EXPLANATIONS ==="]
    for name, verdict, detail in rows:
        lines.append(f"  {verdict:<9} {name}: {detail}")
    lines.append(f"  moved company-factor rows: {summary['moved']} · explained by accepted claims: "
                 f"{summary['explained']} · unexplained: {len(summary['unexplained'])}")
    for t, f in summary["unexplained"][:40]:
        lines.append(f"    UNEXPLAINED {t}/{f}")
    if any(r[1] == "REJECTED" for r in rows):
        lines.append("  -> a REJECTED explanation is an INVESTIGATE finding (exit 3)")
    return "\n".join(lines)
