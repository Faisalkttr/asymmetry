# asymx/valuation.py — reverse DCF: "what must be true to justify today's price?"
def dcf_equity(rev0, g, margin, reinvest_rate, wacc=0.10, years=10,
               terminal_g=0.03, net_debt=0.0):
    ev, rev = 0.0, rev0
    for t in range(1, years+1):
        prev = rev; rev *= (1+g)
        fcf = rev*margin - reinvest_rate*(rev-prev)
        ev += fcf/(1+wacc)**t
    fcf_term = rev*(1+terminal_g)*margin - reinvest_rate*terminal_g*rev
    ev += (fcf_term/(wacc-terminal_g))/(1+wacc)**years
    return ev - net_debt

def implied_growth(price_equity, rev0, margin, reinvest_rate, wacc=0.10, years=10,
                   terminal_g=0.03, net_debt=0.0, lo=-0.50, hi=1.50):
    f = lambda g: dcf_equity(rev0,g,margin,reinvest_rate,wacc,years,terminal_g,net_debt) - price_equity
    if f(lo) > 0: return lo
    if f(hi) < 0: return None      # price unjustifiable even at +150% growth -> expectations red flag
    for _ in range(200):
        mid=(lo+hi)/2
        if f(mid) > 0: hi=mid
        else: lo=mid
    return (lo+hi)/2