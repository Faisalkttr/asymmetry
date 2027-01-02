"""Growth/inflection v0.1 offline diagnostic, no ranking."""
def growth_signal(revenues):
    if len(revenues)<3 or revenues[-2]<=0: return {"status":"UNKNOWN"}
    g=(revenues[-1]/revenues[-2]-1)*100
    prev=(revenues[-2]/revenues[-3]-1)*100 if revenues[-3]>0 else None
    inflection = prev is not None and ((prev<0<g) or (prev>0>g))
    return {"status":"OK","growth_pct":round(g,1),"prev_pct":round(prev,1) if prev is not None else None,
            "inflection":inflection,"flagged":abs(g)>100}
