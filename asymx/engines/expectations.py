"""Expectations Engine — reverse DCF. PROVISIONAL, OFFLINE FIXTURES ONLY.

Policy status: expectations-v0.1-PROVISIONAL. The bounds, the projection window
and the reinvestment simplification are DEVELOPER PROPOSALS awaiting client
freeze (process steps 3-4). No company-level result may be produced, stored or
published until the policy is frozen. Today this module is exercised only by
tests/test_expectations_reverse_dcf.py on invented inputs.

Question answered: given today's enterprise value, what constant revenue growth
rate over the projection window makes a two-stage DCF equal that value? The
answer is the growth the market has embedded UNDER THE STATED ASSUMPTIONS. It
is an input to expectation-gap analysis. It is not a probability, not an
expected return, not a score, not a ranking (Mode A).

Model (deliberately simple, every assumption explicit):
  FCF_t = NOPAT_t - capital_intensity * (Revenue_t - Revenue_{t-1})
  NOPAT_t = Revenue_t * operating_margin * (1 - tax_rate)
  Terminal FCF uses terminal_growth on the final-year revenue, same intensity.
capital_intensity has NO default: a missing reinvestment assumption is
INVALID_INPUTS, never an implicit zero (missing is never zero).

Pure module: no database, no network, no other engine imports.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal

FORMULA_VERSION = "expectations-v0.1-PROVISIONAL"
THRESHOLD_STATUS = "PROVISIONAL_UNVALIDATED"

# Developer proposals, awaiting freeze. Wide on purpose: the solver reports
# NO_SOLUTION_WITHIN_BOUNDS rather than clipping to a bound.
GROWTH_SEARCH_BOUNDS = (Decimal("-0.50"), Decimal("1.00"))
BISECTION_ITERATIONS = 60

SOLVED = "SOLVED"
NO_SOLUTION = "NO_SOLUTION_WITHIN_BOUNDS"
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
    if i.projection_years is None or not isinstance(i.projection_years, int) or i.projection_years < 1:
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
    """Enterprise value under a constant growth rate. Raises nothing; callers
    validate first."""
    g, gt = _dec(growth), i.terminal_growth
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
    rev_t = rev * (Decimal(1) + gt)
    fcf_t = (rev_t * i.current_operating_margin * keep
             - i.capital_intensity * (rev_t - rev))
    ev += (fcf_t / (i.wacc - gt)) * df
    return ev


def _result(status, implied, reason, i, extra=None):
    ev = dict(formula_version=FORMULA_VERSION, threshold_status=THRESHOLD_STATUS,
              inputs={k: (str(getattr(i, k)) if isinstance(getattr(i, k), Decimal)
                          else getattr(i, k)) for k in _REQUIRED},
              projection_years=i.projection_years,
              growth_search_bounds=[str(GROWTH_SEARCH_BOUNDS[0]), str(GROWTH_SEARCH_BOUNDS[1])],
              bisection_iterations=BISECTION_ITERATIONS,
              reason=reason)
    if extra:
        ev.update({k: (str(v) if isinstance(v, Decimal) else v) for k, v in extra.items()})
    return dict(status=status, implied_growth=implied, evidence=ev)


def reverse_dcf(i: ReverseDCFInputs) -> dict:
    """Invert forward_ev for the growth rate. Never clips, never fabricates:
    out-of-bracket targets return NO_SOLUTION_WITHIN_BOUNDS with implied None."""
    reason = _validate(i)
    if reason:
        return _result(INVALID, None, reason, i)
    lo, hi = GROWTH_SEARCH_BOUNDS
    f_lo, f_hi = forward_ev(i, lo), forward_ev(i, hi)
    target = i.enterprise_value
    low_side, high_side = min(f_lo, f_hi), max(f_lo, f_hi)
    if not (low_side <= target <= high_side):
        return _result(NO_SOLUTION, None,
                       "enterprise value outside the searchable growth range", i,
                       extra=dict(ev_at_low_growth=f_lo, ev_at_high_growth=f_hi))
    increasing = f_hi >= f_lo
    for _ in range(BISECTION_ITERATIONS):
        mid = (lo + hi) / 2
        f_mid = forward_ev(i, mid)
        above = f_mid > target
        if above == increasing:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
        if hi - lo < Decimal("1e-12"):
            break
    g = (lo + hi) / 2
    check = forward_ev(i, g)
    return _result(SOLVED, g, None, i, extra=dict(check_ev=check, residual=check - target))
