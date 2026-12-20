# asymx/engines/expectations.py
"""
Expectations Engine: Reverse DCF Solver.
Given current Enterprise Value, solves for the market-implied growth rate 
or terminal margin using a binary search approach.
"""
from dataclasses import dataclass
from decimal import Decimal, getcontext

getcontext().prec = 10

@dataclass
class ValuationInputs:
    enterprise_value: Decimal
    current_revenue: Decimal
    current_operating_margin: Decimal
    wacc: Decimal
    terminal_growth_rate: Decimal
    tax_rate: Decimal
    projection_years: int = 5

def calculate_dcf_ev(inputs: ValuationInputs, implied_growth_rate: Decimal) -> Decimal:
    """Calculates the Enterprise Value given a specific growth rate."""
    ev = Decimal('0')
    revenue = inputs.current_revenue
    discount_factor = Decimal('1')
    
    for year in range(1, inputs.projection_years + 1):
        revenue *= (1 + implied_growth_rate)
        # Assume margin linearly fades to a stable terminal margin (simplified for solver)
        margin = inputs.current_operating_margin 
        nopat = revenue * margin * (1 - inputs.tax_rate)
        
        discount_factor /= (1 + inputs.wacc)
        ev += nopat * discount_factor
        
    # Terminal Value
    terminal_nopat = revenue * (1 + inputs.terminal_growth_rate) * margin * (1 - inputs.tax_rate)
    terminal_value = terminal_nopat / (inputs.wacc - inputs.terminal_growth_rate)
    ev += terminal_value * discount_factor
    
    return ev

def solve_implied_growth(inputs: ValuationInputs, tolerance: Decimal = Decimal('0.0001')) -> Decimal:
    """Binary search to find the growth rate that matches the current EV."""
    low, high = Decimal('-0.50'), Decimal('1.00') # -50% to +100% growth bounds
    
    for _ in range(50): # 50 iterations is more than enough for precision
        mid = (low + high) / 2
        calculated_ev = calculate_dcf_ev(inputs, mid)
        
        if abs(calculated_ev - inputs.enterprise_value) < tolerance:
            return mid
            
        if calculated_ev < inputs.enterprise_value:
            low = mid
        else:
            high = mid
            
    return mid
