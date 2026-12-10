"""
Screener-style gates on HOT candidates + the trade levels shown in every alert.
Backtest and threshold choice: `python -m altscan.filter_study` → docs/ALTSCAN_FILTERS.md.

  long  = HOT (score.hot_kind) AND (OI/market cap ≥ long_oi_mcap_min OR top-trader account L/S ≤ long_top_acc_max)
  short D = HOT while the alt market is weak (median 7d < fade_alt7d_max OR USDT.D 30d > fade_usdtd_30d_min)
          AND account L/S ≥ fade_ls_min AND OI ≥ fade_min_oi_usd — the crowd is long a coin that just pumped.
  long Q  = HOT while the alt market is strong (median 7d > sq_alt7d_min) AND BTC > SMA50 (daily)
          AND account L/S ≤ sq_ls_max AND OI ≥ sq_min_oi_usd — the crowd is short a coin that breaks out.

Data: OI $ from openInterestHist (sumOpenInterestValue), market cap = CoinGecko circulating supply × price
(McapCache, refreshed every few hours, fail-soft), long/short ratios from Binance /futures/data (1h,
fetched only for HOT candidates to stay inside the 1000 req / 5 min limit).
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Dict, Iterable, Optional

import numpy as np
import pandas as pd

from data_loaders.binance_futures import BinanceFutures, fetch_many
from data_loaders.coingecko import CoinMatch, fetch_markets, match_binance

log = logging.getLogger("altscan")


class McapCache:
    """CoinGecko markets, refreshed every `ttl_h` hours; on error keeps the last good copy."""

    def __init__(self, ttl_h: float = 6.0, pages: int = 8):
        self.ttl, self.pages = ttl_h * 3600, pages
        self.markets: Optional[list] = None
        self.at = 0.0

    def get(self, prices: Dict[str, float]) -> Dict[str, CoinMatch]:
        if self.markets is None or time.time() - self.at > self.ttl:
            try:
                self.markets = fetch_markets(self.pages)
                self.at = time.time()
            except Exception as e:  # noqa: BLE001 — market cap is optional context
                log.warning("coingecko: %s", e)
                self.at = time.time() - self.ttl + 1800      # retry in 30 min
        return match_binance(self.markets or [], prices)


def add_mcap(table: pd.DataFrame, caps: Dict[str, CoinMatch]) -> pd.DataFrame:
    t = table.copy()
    sup = t.index.map(lambda s: caps[s].circ_supply / caps[s].mult if s in caps else np.nan)
    t["mcap"] = np.asarray(sup, dtype=float) * t["close"].to_numpy(float)
    oi = t["oi_usd"] if "oi_usd" in t else pd.Series(np.nan, index=t.index)
    t["oi_mcap"] = oi / t["mcap"]
    return t


def add_positioning(client: BinanceFutures, table: pd.DataFrame, symbols: Iterable[str],
                    workers: int = 4) -> pd.DataFrame:
    """ls_acc / top_acc / top_pos (latest 1h value) and taker_1h (mean taker buy/sell ratio of the last hour) for
    `symbols`; NaN for the rest or on error."""
    t = table.copy()
    for c in ("ls_acc", "top_acc", "top_pos", "taker_1h"):
        if c not in t:
            t[c] = np.nan
    syms = [s for s in dict.fromkeys(symbols) if s in t.index]
    if not syms:
        return t
    def one(s):
        d = dict(client.ls_ratios(s))
        if hasattr(client, "taker_ratio"):
            try:
                d["taker_1h"] = client.taker_ratio(s)
            except Exception as e:                     # optional column: never drop the L/S ratios for it
                log.warning("taker_ratio %s: %s", s, str(e)[:120])
        return {k: v for k, v in d.items() if v is not None}
    got = fetch_many(syms, one, workers,
                     on_error=lambda s, e: log.warning("ls_ratios %s: %s", s, str(e)[:120]))
    for s, d in got.items():
        for c, v in d.items():
            t.loc[s, c] = v
    return t


def smart_ok(r, cfg) -> Optional[bool]:
    """Short D smart-money filter under observation (2026-12-10, not traded): top-trader accounts still long
    (top_acc > sm_top_acc_min) and the last hour's taker buying has cooled (taker_1h ≤ sm_taker_1h_max).
    None when either value is missing."""
    try:
        ta, tk = float(r.get("top_acc")), float(r.get("taker_1h"))
    except (TypeError, ValueError):
        return None
    if ta != ta or tk != tk:
        return None
    return ta > cfg.sm_top_acc_min and tk <= cfg.sm_taker_1h_max


def long_gate(t: pd.DataFrame, cfg) -> pd.Series:
    if not cfg.long_gate:
        return pd.Series(True, index=t.index)
    ok = pd.Series(False, index=t.index)
    if cfg.long_oi_mcap_min is not None and "oi_mcap" in t:
        ok |= t["oi_mcap"].fillna(-1) >= cfg.long_oi_mcap_min
    if cfg.long_top_acc_max is not None and "top_acc" in t:
        ok |= t["top_acc"].fillna(np.inf) <= cfg.long_top_acc_max
    return ok


def bt_hot_events(t: pd.DataFrame, store, cfg, cooldown_h: Optional[float] = None) -> pd.Series:
    """Backtest-style HOT events: main tier, scored on the last closed 1h bar without OI (B_bt / X_bt from scan),
    each new bar processed once, at most one event per coin per cooldown_h (first HOT hour, like
    altscan.cycles.cooldown). Short D / long Q are only checked on these events."""
    cooldown_h = cfg.cooldown_h if cooldown_h is None else cooldown_h
    out = pd.Series(False, index=t.index)
    if "B_bt" not in t or "bt_bar" not in t:
        return out
    main = t["tier"] != "small" if "tier" in t else pd.Series(True, index=t.index)
    hot = pd.Series(False, index=t.index)
    if cfg.hot_breakout is not None:
        hot |= (t["B_bt"] >= cfg.hot_breakout) & (t["chg24_bt"] < cfg.hot_breakout_max_chg24)
    if cfg.hot_combo is not None:
        hot |= t["X_bt"] >= cfg.hot_combo
    hot &= main
    bars = pd.to_datetime(t["bt_bar"], utc=True)
    done = store.get("bt_last_bar")
    done = pd.Timestamp(done) if done else None
    for sym in t.index[hot.fillna(False).to_numpy()]:
        b = bars[sym]
        if done is not None and b <= done:
            continue                                  # this closed bar was already evaluated
        last = store.get(f"bt_hot_{sym}")
        if last is None or b - pd.Timestamp(last) >= pd.Timedelta(hours=cooldown_h):
            out[sym] = True
            store.set(f"bt_hot_{sym}", b.isoformat())
    if bars.notna().any():
        newest = bars.max()
        if done is None or newest > done:
            store.set("bt_last_bar", newest.isoformat())
    return out


def fade_mask(t: pd.DataFrame, long_hot: pd.Series, alt7d: float, cfg,
              usdtd_30d: Optional[float] = None) -> pd.Series:
    """Short "D" candidates among long-HOT rows (long_hot: bool Series over t)."""
    weak = alt7d < cfg.fade_alt7d_max or (
        cfg.fade_usdtd_30d_min is not None and usdtd_30d is not None and usdtd_30d > cfg.fade_usdtd_30d_min)
    if cfg.fade_mode == "off" or not weak:
        return pd.Series(False, index=t.index)
    m = long_hot.reindex(t.index).fillna(False).astype(bool)
    if cfg.fade_ls_min is not None:
        m &= t["ls_acc"].fillna(0) >= cfg.fade_ls_min if "ls_acc" in t else False
    if cfg.fade_min_oi_usd and "oi_usd" in t:
        m &= t["oi_usd"].fillna(0) >= cfg.fade_min_oi_usd
    return m


def squeeze_mask(t: pd.DataFrame, long_hot: pd.Series, alt7d: float, btc_up: Optional[bool], cfg) -> pd.Series:
    """Long "Q" candidates among long-HOT rows: strong alts, BTC above SMA50, crowd short, enough OI."""
    if cfg.sq_mode == "off" or not (alt7d > cfg.sq_alt7d_min) or (cfg.sq_btc_sma50 and not btc_up) \
            or "ls_acc" not in t:
        return pd.Series(False, index=t.index)
    m = long_hot.reindex(t.index).fillna(False).astype(bool)
    m &= t["ls_acc"].fillna(np.inf) <= cfg.sq_ls_max
    if cfg.sq_min_oi_usd and "oi_usd" in t:
        m &= t["oi_usd"].fillna(0) >= cfg.sq_min_oi_usd
    return m


@dataclass
class Levels:
    side: int            # 1 long, -1 short
    entry: float
    tp: float
    sl: float
    hold_h: int
    how: str             # e.g. "+20% / −10%" or "4 / 2 ATR 4h"

    @property
    def tp_pct(self) -> float:
        return abs(self.tp / self.entry - 1) * 100

    @property
    def sl_pct(self) -> float:
        return abs(self.sl / self.entry - 1) * 100

    @property
    def rr(self) -> float:
        return self.tp_pct / self.sl_pct if self.sl_pct else float("nan")


def levels(r: pd.Series, kind: str, cfg) -> Levels:
    """TP/SL for an alert, same rules as the backtest (filter_study) and the live tracker."""
    px = float(r["close"])
    if kind == "Q":
        return Levels(1, px, px * (1 + cfg.sq_tp_pct / 100), px * (1 - cfg.sq_sl_pct / 100), cfg.sq_hold_h,
                      f"TP +{cfg.sq_tp_pct:g}% / SL −{cfg.sq_sl_pct:g}%")
    if kind in ("R", "D"):
        atr = r.get("atr_4h")
        if cfg.fade_sl_atr and atr is not None and not (isinstance(atr, float) and math.isnan(atr)) and atr > 0:
            sl_d = min(cfg.fade_sl_atr * atr / px, 0.25)
            tp_d = min(cfg.fade_tp_atr * atr / px, 0.5)
            how = f"TP {cfg.fade_tp_atr:g} ATR / SL {cfg.fade_sl_atr:g} ATR 4h"
        else:
            sl_d, tp_d = cfg.fade_sl_pct / 100, cfg.fade_tp_pct / 100
            how = f"TP −{cfg.fade_tp_pct:g}% / SL +{cfg.fade_sl_pct:g}%"
        return Levels(-1, px, px * (1 - tp_d), px * (1 + sl_d), cfg.fade_hold_h, how)
    return Levels(1, px, px * (1 + cfg.win_pct / 100), px * (1 - cfg.loss_pct / 100), cfg.horizon_h,
                  f"TP +{cfg.win_pct:g}% / SL −{cfg.loss_pct:g}%")
