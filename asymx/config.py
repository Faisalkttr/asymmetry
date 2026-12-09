import os
from dataclasses import dataclass

@dataclass
class Settings:
    neon_dsn: str = os.environ.get("NEON_DSN", "")
    sec_ua: str = os.environ.get("SEC_UA", "ASYM-X Research you@yourdomain.com")
    fred_key: str = os.environ.get("FRED_API_KEY", "")
    twelvedata_key: str = os.environ.get("TWELVEDATA_API_KEY", "")
    price_budget: int = int(os.environ.get("PRICE_BUDGET", "600"))
    universe_size: int = int(os.environ.get("UNIVERSE_SIZE", "500"))

S = Settings()