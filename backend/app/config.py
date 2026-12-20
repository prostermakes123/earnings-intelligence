"""Application configuration.

All values can be overridden with environment variables (see .env.example).
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("ECI_DATA_DIR", PROJECT_ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'earnings.db').as_posix()}"

# Market data provider. "yahoo" needs no API key; "none" disables live prices.
MARKET_PROVIDER = os.getenv("MARKET_PROVIDER", "yahoo").lower()
BENCHMARK_SYMBOL = os.getenv("BENCHMARK_SYMBOL", "SPY")

# Optional. If set, the Finnhub provider becomes available for company data.
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")

# Optional bearer token. When set, every /api route except /api/health requires
# `Authorization: Bearer <token>`. Leave empty for local single-user development.
API_TOKEN = os.getenv("ECI_API_TOKEN", "")

# Default analysis engine. "lexicon" is deterministic and always available.
# "finbert" is used automatically when transformers + torch are installed.
DEFAULT_MODEL = os.getenv("ECI_DEFAULT_MODEL", "lexicon")

# Upload guard rails
MAX_UPLOAD_BYTES = int(os.getenv("ECI_MAX_UPLOAD_BYTES", str(8 * 1024 * 1024)))

# CORS origins for the Vite dev server
CORS_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ECI_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if o.strip()
]

DEFAULT_SETTINGS = {
    "drift_threshold": 0.15,
    "event_windows": [1, 3, 5, 10, 20],
    "transaction_cost_bps": 5,
    "min_backtest_samples": 5,
    "notify_on_new_analysis": True,
    "notify_on_drift": True,
    "notify_on_guidance_change": True,
    "default_model": DEFAULT_MODEL,
    "earnings_cap_floor_billion": 200,
    "upcoming_cap_floor_billion": 300,
}
