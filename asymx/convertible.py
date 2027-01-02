"""R6 convertible exposure diagnostic, no severity auto."""
def convertible_exposure(debt_amount, conversion_price=None, maturity=None):
    if debt_amount is None: return {"status":"UNKNOWN","reason":"no verified debt"}
    if conversion_price is None or maturity is None:
        return {"status":"UNKNOWN_SEVERITY","amount":debt_amount}
    return {"status":"OK","amount":debt_amount,"conversion_price":conversion_price,"maturity":maturity}
