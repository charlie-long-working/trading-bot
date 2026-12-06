"""Thresholds and knobs for the altcoin scanner. Values calibrated by `python -m altscan.calibrate`."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ALTSCAN_DATA_DIR", ROOT / "data" / "altscan"))


@dataclass(frozen=True)
class Config:
    # universe
    top_n: int = 300
    min_quote_vol: float = 2e6          # USDT, 24h
    min_age_days: int = 14
    # "small" tier: every other COIN perp (below min_quote_vol or beyond top_n). Own thresholds,
    # no 15m data (keeps openInterestHist under Binance's 1000 req / 5 min per IP).
    small_tier: bool = True
    small_min_quote_vol: float = 0.0
    small_hot_breakout: Optional[float] = None    # set by calibrate (None = digest only)
    small_hot_combo: Optional[float] = None
    # data
    kline_limit: int = 499              # 1h bars (~20.8 days), weight 2
    oi_limit: int = 72                  # 1h OI points
    workers: int = 8
    # instant alert thresholds (None = digest only). Calibrated 2026-11-07→12-06, see
    # docs/ALTSCAN_CALIBRATION.md: B≥85 (24h move <30%) or X≥70 → ~8/day, win 31% vs 7.7% base.
    # A (accumulation) showed no edge on its own in that window → digest only.
    hot_breakout: Optional[float] = 85.0      # score B
    hot_breakout_max_chg24: float = 30.0      # skip breakouts already up this much in 24h
    hot_combo: Optional[float] = 70.0         # composite X
    hot_accum: Optional[float] = None         # score A
    hot_rs: Optional[float] = None            # score C
    btc_dump_4h_pct: float = -3.0             # tag only (too few samples to filter on)
    # 15m trigger (score F), evaluated right after each 15m close; context = last closed 1h bar
    # calibrate_fast (2026-11-06→12-06): F≥85 & (X1h≥50|C1h≥60) → ~8/day, win 25% but loss 51%,
    # EV ≈ 0 vs +1.4% for the 1h rule → "shadow": logged + tracked + shown in digest, not alerted.
    fast_mode: str = "shadow"                 # "shadow" | "alert"
    hot_fast: Optional[float] = 85.0          # score F
    fast_ctx_x: Optional[float] = 50.0        # 1h X ≥ this …
    fast_ctx_c: Optional[float] = 60.0        # … or 1h C ≥ this
    # "R" fade: short a long-HOT coin when the alt market is weak (median 7d return of the main tier < 0).
    # 6-month research (2026-06 → 11): +0.56%/trade out-of-sample, CI90 +0.28…+0.85%, every month > 0,
    # but slightly negative 2026-11-07 → 12-06 → shadow until the live tracker confirms it.
    fade_mode: str = "shadow"                 # "shadow" | "alert" | "off"
    fade_alt7d_max: float = 0.0               # market filter: median 7d % change of main tier below this
    fade_tp_pct: float = 10.0
    fade_sl_pct: float = 5.0
    fade_hold_h: int = 24
    kline15_limit: int = 499                  # 15m bars (~5.2 days), weight 2
    oi15_limit: int = 12                      # 15m OI points (3h)
    cooldown_h: float = 6.0
    # digest / report
    digest_every_h: int = 4
    digest_top: int = 10
    digest_per_kind: int = 5
    daily_report_hour_vn: int = 8
    # outcome tracking: "win" = +win_pct before -loss_pct within horizon
    win_pct: float = 20.0
    loss_pct: float = 10.0
    horizon_h: int = 72
    # cost/safety watchdog (altscan/watchdog.py)
    lifetime_days: int = 60                   # remind to download DB + destroy the VPS
    tx_alert_gb: tuple = (50.0, 200.0, 500.0)  # outbound GB/month that means "not just the bot"


CFG = Config()

STABLE_BASES = {
    "USDT", "USDC", "FDUSD", "TUSD", "BUSD", "USDP", "DAI", "USDE", "USD1", "PYUSD", "RLUSD",
    "EUR", "EURI", "AEUR", "XUSD", "BFUSD", "USDS", "FRAX", "LUSD", "GUSD", "SUSD",
}
# BTC/ETH are the benchmark; gold tokens track XAU, not the altcoin cycle
EXCLUDE_BASES = {"BTC", "ETH", "WBTC", "XAUT", "PAXG"} | STABLE_BASES

# Binance underlyingSubType labels that say nothing about the sector
GENERIC_SECTORS = {"Crypto", "USDC", "Cross Pair"}
