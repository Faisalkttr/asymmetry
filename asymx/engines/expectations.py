"""Expectations Engine — reverse DCF. PROVISIONAL, OFFLINE FIXTURES ONLY.

Policy status: expectations-v0.1-PROVISIONAL. Bounds, projection window and the
reinvestment simplification are DEVELOPER PROPOSALS awaiting client freeze
(process steps 3-4). No company-level result may be produced, stored or
published until the policy is frozen. Today this module is exercised only by
tests/test_expectations_reverse_dcf.py on invented inputs.

Question answered: given today's enterprise value, what constant revenue growth
rate over the projection window makes a two-stage DCF equal that value? The
answer is the growth the market has embedded UNDER THE STATED ASSUMPTIONS. It
is not a probability, not an expected return, not a score, not a ranking.

Model (every assumption explicit):
  FCF_t = NOPAT_t - capital_intensity * (Revenue_t - Revenue_{t-1})
  NOPAT_t = Revenue_t * operating_margin * (1 - tax_rate)
  Terminal FCF uses terminal_growth on the final-year revenue, same intensity.
capital_intensity has NO default: a missing reinvestment assumption is
INVALID_INPUTS, never an implicit zero (missing is never zero).

Solver: EV(g) is NOT guaranteed monotonic under this terminal-value form
(incremental ROIC vs WACC decides the interim slope; the terminal base can
dominate either way). A single bisection would silently return one root of
several. We therefore scan a fixed grid, bisect every sign change, and:
  * zero roots      -> NO_SOLUTION_WITHIN_BOUNDS (never a clipped bound)
  * exactly one     -> SOLVED
  * more than one   -> MULTIPLE_SOLUTIONS, implied_growth None, roots listed.
Refusing to pick silently is the policy position, not an inconvenience.

Pure module: no database, no network, no other engine imports.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal

FORMULA_VERSION = "expectations-v0.1-PROVISIONAL"
THRESHOLD_STATUS = "PROVISIONAL_UNVALIDATED"

GROWTH_SEARCH_BOUNDS = (Decimal("-0.50"), Decimal("1.00"))
GRID_POINTS = 241                 # step 0.00625 across the bounds
BISECTION_ITERATIONS = 60

SOLVED = "SOLVED"
NO_SOLUTION = "NO_SOLUTION_WITHIN_BOUNDS"
MULTIPLE = "MULTIPLE_SOLUTIONS"
INVALID = "INVALID_INPUTS"

_REQUIRED = ("enterprise_value", "current_revenue", "current_operating_margin",
             "tax_rate", "wacc", "terminal_growth", "capital_intensity")


@dataclass(frozen=True)
class ReverseDCFInputs:
    enterprise_value: Decimal | None
    current_revenue: Decimal | None
    current_operating_margin: Decimal | None   # EBIT / revenue, may be negative
    tax_rate: Decimal | None
    wacc: Decimal | None
    terminal_growth: Decimal | None
    capital_intensity: Decimal | None          # incremental IC per $ of new revenue
    projection_years: int = 5


def _dec(v):
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _validate(i: ReverseDCFInputs):
    missing = [k for k in _REQUIRED if getattr(i, k) is None]
    if missing:
        return "missing required input: " + ", ".join(missing)
    if not isinstance(i.projection_years, int) or i.projection_years < 1:
        return "projection_years must be a positive integer"
    if i.enterprise_value <= 0:
        return "enterprise_value must be positive"
    if i.current_revenue <= 0:
        return "current_revenue must be positive"
    if not (Decimal(0) <= i.tax_rate < Decimal(1)):
        return "tax_rate outside [0, 1)"
    if i.wacc <= 0:
        return "wacc must be positive"
    if i.wacc <= i.terminal_growth:
        return "wacc must exceed terminal_growth"
    if i.capital_intensity < 0:
        return "capital_intensity must be non-negative"
    return None


def forward_ev(i: ReverseDCFInputs, growth) -> Decimal:
    g = _dec(growth)
    rev = i.current_revenue
    keep = Decimal(1) - i.tax_rate
    ev = Decimal(0)
    df = Decimal(1)
    for _ in range(i.projection_years):
        prev = rev
        rev = rev * (Decimal(1) + g)
        fcf = rev * i.current_operating_margin * keep - i.capital_intensity * (rev - prev)
        df /= (Decimal(1) + i.wacc)
        ev += fcf * df
    rev_t = rev * (Decimal(1) + i.terminal_growth)
    fcf_t = (rev_t * i.current_operating_margin * keep
             - i.capital_intensity * (rev_t - rev))
    ev += (fcf_t / (i.wacc - i.terminal_growth)) * df
    return ev


def _grid_roots(i: ReverseDCFInputs, target: Decimal) -> list:
    lo, hi = GROWTH_SEARCH_BOUNDS
    gs = [lo + (hi - lo) * Decimal(k) / Decimal(GRID_POINTS - 1)
          for k in range(GRID_POINTS)]
    fs = [forward_ev(i, g) - target for g in gs]
    roots = []
    for idx in range(GRID_POINTS - 1):
        a, b, fa = gs[idx], gs[idx + 1], fs[idx]
        if fa == 0:
            roots.append(a)
            continue
        fb = fs[idx + 1]
        if fa * fb < 0:
            lo_, hi_, flo = a, b, fa
            for _ in range(BISECTION_ITERATIONS):
                mid = (lo_ + hi_) / 2
                fm = forward_ev(i, mid) - target
                if flo * fm <= 0:
                    hi_ = mid
                else:
                    lo_, flo = mid, fm
                if hi_ - lo_ < Decimal("1e-12"):
                    break
            roots.append((lo_ + hi_) / 2)
    if fs[-1] == 0:
        roots.append(gs[-1])
    return roots


def _result(status, implied, reason, i, extra=None):
    ev = dict(formula_version=FORMULA_VERSION, threshold_status=THRESHOLD_STATUS,
              inputs={k: (str(getattr(i, k)) if isinstance(getattr(i, k), Decimal)
                          else getattr(i, k)) for k in _REQUIRED},
              projection_years=i.projection_years,
              growth_search_bounds=[str(GROWTH_SEARCH_BOUNDS[0]), str(GROWTH_SEARCH_BOUNDS[1])],
              grid_points=GRID_POINTS, reason=reason)
    if extra:
        ev.update({k: (str(v) if isinstance(v, Decimal) else v) for k, v in extra.items()})
    return dict(status=status, implied_growth=implied, evidence=ev)


def reverse_dcf(i: ReverseDCFInputs) -> dict:
    reason = _validate(i)
    if reason:
        return _result(INVALID, None, reason, i)
    target = i.enterprise_value
    roots = _grid_roots(i, target)
    if not roots:
        return _result(NO_SOLUTION, None,
                       "enterprise value outside the searchable growth range", i,
                       extra=dict(ev_at_low_growth=forward_ev(i, GROWTH_SEARCH_BOUNDS[0]),
                                  ev_at_high_growth=forward_ev(i, GROWTH_SEARCH_BOUNDS[1])))
    if len(roots) > 1:
        return _result(MULTIPLE, None,
                       "more than one growth rate reproduces the enterprise value; "
                       "refusing to pick silently", i,
                       extra=dict(roots=roots, root_count=len(roots)))
    g = roots[0]
    check = forward_ev(i, g)
    return _result(SOLVED, g, None, i,
                   extra=dict(check_ev=check, residual=check - target))
