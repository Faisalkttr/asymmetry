# asymx/asymmetry.py
from dataclasses import dataclass
from typing import Literal, Optional

@dataclass(frozen=True)
class Scenario:
    name: Literal["bear","base","bull","outlier"]
    prob: float; ret: float; permanent_loss: float = 0.0

@dataclass(frozen=True)
class ScenarioSet:
    bear: Scenario; base: Scenario; bull: Scenario; outlier: Scenario
    def __post_init__(self):
        s = sum(x.prob for x in (self.bear,self.base,self.bull,self.outlier))
        if abs(s-1.0) > 1e-6: raise ValueError(f"probabilities must sum to 1 (got {s})")
        for x in (self.bear,self.base,self.bull,self.outlier):
            if not 0 <= x.prob <= 1: raise ValueError("prob out of range")
            if x.ret <= -1.0: raise ValueError("return cannot be <= -100%")
            if not 0 <= x.permanent_loss <= 1: raise ValueError("permanent_loss out of range")

def expected_value(ss) -> float:
    return sum(x.prob*x.ret for x in (ss.bear,ss.base,ss.bull,ss.outlier))

def asymmetry_ratio(ss) -> Optional[float]:
    num = ss.bull.prob*ss.bull.ret + ss.outlier.prob*ss.outlier.ret
    den = sum(x.prob*x.permanent_loss for x in (ss.bear,ss.base,ss.bull,ss.outlier))
    return num/den if den > 0 else None

def ar_band(ar):
    if ar is None: return "UNRANKED"
    if ar < 1.5: return "REJECT"
    if ar < 2.5: return "WATCHLIST"
    if ar < 4.0: return "RESEARCH_CANDIDATE"
    return "PRIORITY_INVESTIGATION"