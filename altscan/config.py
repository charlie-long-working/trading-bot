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
    # Short D (kind "D", from 2026-12-10, user choice). Replaces short R. A long-HOT coin is shorted when
    #   (alt market weak: median 7d of the main tier < fade_alt7d_max OR USDT.D proxy 30d change > fade_usdtd_30d_min)
    #   AND all-accounts L/S ≥ fade_ls_min (crowd long) AND OI ≥ fade_min_oi_usd.
    # Exits TP −18% / SL +10% / 72h. Backtest 2021-03 → 2026-12 (docs/ALTSCAN_STRATEGY_DL.md, ~150 trades/yr):
    # +1.5%/trade, win 54%, $2,000 at 25% equity/trade → ×17 in 6 years, DD −30%; last 12 months only +0.3%/trade.
    fade_mode: str = "alert"                  # "shadow" | "alert" | "off"
    fade_alt7d_max: float = 0.0
    fade_usdtd_30d_min: Optional[float] = 0.0  # None = alt7d only (USDT.D proxy: altscan/macro.py)
    fade_ls_min: Optional[float] = 1.5
    fade_min_oi_usd: float = 2e6
    fade_tp_atr: float = 4.0                  # ATR mode only: target = entry − 4 × ATR(4h)
    fade_sl_atr: Optional[float] = None       # ATR mode: stop = entry + k × ATR(4h); None → % levels below
    fade_tp_pct: float = 18.0
    fade_sl_pct: float = 10.0
    fade_hold_h: int = 72
    # Long ép short (kind "Q", from 2026-12-10): long-HOT coin AND alt market strong (alt7d > sq_alt7d_min)
    # AND BTC daily close > SMA50 AND all-accounts L/S ≤ sq_ls_max (crowd short) AND OI ≥ sq_min_oi_usd.
    # TP +40% / SL −10% / 72h. Backtest 2021-26: 101 trades (~17/yr), win 47%, +7%/trade, avg win +25%.
    sq_mode: str = "alert"                    # "alert" | "shadow" | "off"
    sq_alt7d_min: float = 0.0
    sq_ls_max: float = 0.8
    sq_min_oi_usd: float = 2e6
    sq_btc_sma50: bool = True
    sq_tp_pct: float = 40.0
    sq_sl_pct: float = 10.0
    sq_hold_h: int = 72
    # smart-money filter for short D, LOGGED ONLY from 2026-12-10 (signals.taker_1h + tag "SM ✓/✗"); thresholds =
    # Q1 top_acc / Q3 taker_1h of the 2021-11→2024-05 short D events (research/altscan_strategy_dl/smart2.py)
    sm_top_acc_min: float = 1.65
    sm_taker_1h_max: float = 1.32
    # long HOT (B/X) stays an alert only: 2021-26 negative in nearly every regime → never auto-traded
    trade_long_hot: bool = False
    # long gate (screener): live HOT was ≈ −0.9%/trade over 6 months. Keep only HOT where OI/market cap ≥ 0.2
    # OR top-trader account L/S ≤ 1 → ~4/day, +0.56%/trade, 5/7 months > 0, CI90 −0.2…+1.4% (weak edge).
    # Rejected HOT are stored as shadow kind "L" so the live tracker keeps comparing both.
    long_gate: bool = False             # user 08/12: báo mọi long HOT (backtest 5 năm: gate chỉ +0.28%/lệnh)
    long_oi_mcap_min: Optional[float] = 0.2
    long_top_acc_max: Optional[float] = 1.0
    mcap_refresh_h: float = 6.0
    # Bốn mùa BTC (altscan/seasons.py, docs/ALTSCAN_SEASONS.md). Mùa = BTC vs SMA200 và SMA50 vs SMA200, nến ngày.
    # "block": tín hiệu ngược mùa không gửi, lưu shadow "SL" (long) / "SR" (short) để tracker so sánh;
    # "tag": gửi hết, chỉ gắn nhãn mùa; "off": không tính mùa.
    # 2021–26 (~4.000 HOT long TP20/SL10): Xuân −1.67%/lệnh, Hạ −0.79, Thu −0.14, Đông −0.26 → long chỉ để ở Thu/Đông.
    # short R: Hạ +0.45 (dương cả 21–24 và 25–26), Đông −0.21, Thu −0.93, Xuân −0.03 → short chỉ ở Hạ/Đông.
    season_filter: str = "block"
    season_long_allow: tuple = ("Thu", "Đông")
    season_short_allow: tuple = ("Hạ", "Đông")
    season_long_if_neg_funding: bool = True   # funding alt trung vị < 0 (short đông) → cho long mọi mùa
    season_alert_change: bool = True          # gửi tin khi mùa (50/200) đổi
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
