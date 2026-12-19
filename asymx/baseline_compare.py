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
Survival (untouched by Decision A): any cell move is INVESTIGATE (FactSet.ttm is shared, so the
AMSC guard may legitimately move a row; it still needs an explanation).
"""
import json

BAD = {"REGRESSION", "INVESTIGATE"}


def load(path):
    with open(path) as f:
        return json.load(f)


def _vec(counter, order):
    return [int(counter.get(s, 0)) for s in order]


def compare_quality(current, basis, baseline, n):
    """current: {factor: Counter/dict by state}; basis: (companies, keys)."""
    q = baseline["quality"]
    order = q["states_order"]
    ia, ip, iu, ina = (order.index(x) for x in ("AVAILABLE", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE"))
    out = []
    for f, base in q["factors"].items():
        cur = _vec(current.get(f, {}), order)
        if cur == base:
            out.append((f, "SAME", f"{cur}")); continue
        if sum(cur) != n:
            out.append((f, "REGRESSION", f"row sums to {sum(cur)}, target {n}: {cur}")); continue
        if cur[ina] != base[ina]:
            out.append((f, "REGRESSION", f"NOT_APPLICABLE moved {base[ina]} -> {cur[ina]}")); continue
        if cur[iu] > base[iu] or (cur[ia] + cur[ip]) < (base[ia] + base[ip]):
            out.append((f, "REGRESSION", f"wrong direction: UNKNOWN {base[iu]}->{cur[iu]}, "
                                         f"A+P {base[ia]+base[ip]}->{cur[ia]+cur[ip]}")); continue
        out.append((f, "EXPECTED_MOVE", f"{base} -> {cur} (explain by rows: Decision A, JAKK, AMSC)"))
    bc, bk = q["basis_guard"]["companies_with_discontinuity"], q["basis_guard"]["discontinuous_economic_keys"]
    cc, ck = basis
    for name, b, c in (("basis companies", bc, cc), ("basis keys", bk, ck)):
        if c == b:
            out.append((name, "SAME", str(c)))
        elif c < b:
            out.append((name, "EXPECTED_MOVE", f"{b} -> {c} (Decision A relative materiality)"))
        else:
            out.append((name, "REGRESSION", f"{b} -> {c}: basis counts may only fall"))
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
    return out


def render(title, rows, baseline=None):
    lines = [f"=== BASELINE COMPARISON: {title} ==="]
    for name, verdict, detail in rows:
        lines.append(f"  {verdict:<16} {name}: {detail}")
    for m in (baseline or {}).get("pre_registered_expected_moves", []):
        t = ",".join(m["tickers"]) or "run-time"
        lines.append(f"  PRE-REGISTERED   {m['reason']} [{t}]")
    bad = [r for r in rows if r[1] in BAD]
    exp = sum(1 for r in rows if r[1] == "EXPECTED_MOVE")
    pre = sum(1 for r in rows if r[1] == "PRE_EXISTING")
    if bad:
        lines.append(f"  -> FAIL: {len(bad)} row(s) need investigation")
    else:
        lines.append(f"  -> NO UNEXPLAINED MOVES. Still open: {exp} expected move(s) need a row-level "
                     f"explanation; {pre} known pre-existing defect(s) remain. This is not an acceptance.")
    return "\n".join(lines), bool(bad)
