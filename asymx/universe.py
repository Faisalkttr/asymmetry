SHELL_SIC = {"6770"}

def latest_shares(cf):
    best = None
    for ns in ("dei", "us-gaap"):
        for tag in ("EntityCommonStockSharesOutstanding", "CommonStockSharesOutstanding"):
            for unit in cf.get("facts", {}).get(ns, {}).get(tag, {}).get("units", {}).values():
                for e in unit:
                    if "end" in e and (best is None or e["end"] > best["end"]):
                        best = e
    return float(best["val"]) if best else None

def operating_quarters(cf):
    periods = set()
    for tag in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
        for unit in cf.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).values():
            for e in unit:
                if e.get("form") in ("10-Q", "10-K") and float(e.get("val", 0)) > 0:
                    periods.add(e["end"])
    return len(periods)

def qualifies(last_close, adv, shares, quarters):
    if last_close is None or adv is None or shares is None:
        return False
    cap = last_close * shares
    return (last_close > 2.0 and adv > 1_000_000
            and 100_000_000 <= cap <= 20_000_000_000 and quarters >= 8)