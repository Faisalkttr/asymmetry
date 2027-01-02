"""PIT backtest harness: implied vs subsequent actual, diagnostic."""
def backtest_row(ticker, implied_pct, actual_pct):
    if implied_pct is None or actual_pct is None:
        return {"ticker":ticker,"status":"UNKNOWN"}
    gap=actual_pct-implied_pct
    return {"ticker":ticker,"status":"OK","gap_pp":round(gap,1),
            "false_positive": gap>20 and actual_pct<0}
