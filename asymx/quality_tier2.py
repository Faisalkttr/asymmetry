"""Quality Tier2 ROIC diagnostic."""
def roic(nopat, invested_capital):
    if nopat is None or not invested_capital or invested_capital<=0:
        return {"status":"UNKNOWN"}
    return {"status":"OK","roic":nopat/invested_capital}
def gross_margin(revenue, cost):
    if not revenue: return {"status":"UNKNOWN"}
    return {"status":"OK","gross_margin":(revenue-cost)/revenue}
