"""Market-data PIT schema (client R9). No manufactured timestamps."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime

QUALITY = ("observed", "adjusted", "reconstructed_availability", "verified_pit")

@dataclass(frozen=True)
class MarketObservation:
    security_id: str
    observation_date: date
    available_at: datetime
    retrieved_at: datetime
    provider: str
    close: float
    adjusted_close: float | None
    volume: int | None
    corporate_action_factor: float | None
    quality_status: str
    snapshot_version: str

    def validate(self):
        assert self.quality_status in QUALITY
        assert self.available_at <= self.retrieved_at
        assert self.close > 0
        return True

def pit_price(obs, asof):
    """Latest observation available by asof; never future data."""
    eligible = [o for o in obs if o.available_at.date() <= asof]
    return max(eligible, key=lambda o: o.available_at) if eligible else None
