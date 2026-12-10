"""One scan cycle: universe → fetch klines + OI for every coin → features → scores."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from altscan.config import CFG, Config
from altscan.features import add_btc_context, fast_features, hourly_features, snapshot_rs_rank
from altscan.score import score_fast, score_frame
from altscan.universe import Coin, build_universe, funding_map
from data_loaders.binance_futures import BinanceFutures, fetch_many

log = logging.getLogger("altscan")


@dataclass
class ScanResult:
    table: pd.DataFrame                     # one row per symbol, scored (index = symbol)
    klines: Dict[str, pd.DataFrame]         # raw 1h klines (reused by the outcome tracker)
    btc: pd.DataFrame                       # BTC features
    coins: Dict[str, Coin]
    started: pd.Timestamp
    seconds: float
    errors: Dict[str, str] = field(default_factory=dict)


class UniverseCache:
    """exchangeInfo changes rarely: refresh once every `ttl_h` hours."""

    def __init__(self, ttl_h: float = 12.0):
        self.ttl = ttl_h * 3600
        self.info: Optional[dict] = None
        self.at = 0.0

    def get(self, client: BinanceFutures) -> dict:
        if self.info is None or time.time() - self.at > self.ttl:
            self.info = client.exchange_info()
            self.at = time.time()
        return self.info


def run_scan(client: BinanceFutures, cfg: Config = CFG, cache: Optional[UniverseCache] = None,
             symbols: Optional[List[str]] = None) -> ScanResult:
    t0 = time.time()
    now = pd.Timestamp.now(tz="UTC")
    info = (cache or UniverseCache()).get(client)
    tickers = client.tickers_24h()
    coins = build_universe(info, tickers, cfg)
    if symbols:
        want = set(symbols)
        coins = [c for c in coins if c.symbol in want]
    fund = funding_map(client.premium_index())
    errors: Dict[str, str] = {}

    tiers = {c.symbol: c.tier for c in coins}

    def one(sym: str):
        kl = client.klines(sym, "1h", cfg.kline_limit)
        if sym == "BTCUSDT":
            return kl, None, None, None
        oi = client.oi_hist(sym, "1h", cfg.oi_limit)
        fast = cfg.hot_fast is not None and tiers.get(sym) == "main"   # 15m only for the main tier
        kl15 = client.klines(sym, "15m", cfg.kline15_limit) if fast else None
        oi15 = client.oi_hist(sym, "15m", cfg.oi15_limit) if fast else None
        return kl, oi, kl15, oi15

    raw = fetch_many([c.symbol for c in coins] + ["BTCUSDT"], one, cfg.workers,
                     on_error=lambda s, e: errors.__setitem__(s, str(e)[:200]))
    if "BTCUSDT" not in raw:
        raise RuntimeError(f"BTC klines failed: {errors.get('BTCUSDT')}")
    btc = hourly_features(raw["BTCUSDT"][0], now=now)

    rows = []
    klines: Dict[str, pd.DataFrame] = {"BTCUSDT": raw["BTCUSDT"][0]}
    for c in coins:
        if c.symbol not in raw:
            continue
        kl, oi, kl15, oi15 = raw[c.symbol]
        if len(kl) < 200:   # listed < ~8 days of 1h bars
            errors[c.symbol] = f"only {len(kl)} bars"
            continue
        klines[c.symbol] = kl
        f = add_btc_context(hourly_features(kl, oi, fund.get(c.symbol), now=now), btc)
        last = f.iloc[-1].copy()
        prev = f.iloc[-2]
        last["symbol"] = c.symbol
        last["tier"] = c.tier
        last["bar_time"] = f.index[-1]
        # breakout on the last *closed* bar counts too (forming bar volume is partial)
        last["_prev"] = prev
        fc = f[f["closed"]] if "closed" in f else f.iloc[:-1]
        last["_bt"] = fc.iloc[-1] if len(fc) else prev        # last CLOSED 1h bar: backtest-style scoring
        last["_bt_bar"] = fc.index[-1] if len(fc) else f.index[-2]
        # 15m trigger on the last *closed* 15m bar (the cycle runs right after a 15m close)
        if kl15 is not None and len(kl15) > 300:
            f15 = fast_features(kl15, oi15, now=now)
            f15 = f15[f15["closed"]]
            if len(f15):
                r15 = f15.iloc[-1]
                for k in ("close15", "chg_15m", "chg_1h_15", "vol_x15", "brk15_72h", "brk15_24h",
                          "dist15_hi72", "close_pos15", "oi15_chg_15m", "oi15_chg_1h"):
                    last[k] = r15[k]
                last["bar15_time"] = f15.index[-1]
        rows.append(last)

    if not rows:
        raise RuntimeError("no symbol scanned")
    table = pd.DataFrame([r.drop(["_prev", "_bt", "_bt_bar"]) for r in rows]).set_index("symbol")
    prev = pd.DataFrame([r["_prev"] for r in rows], index=table.index)
    table["rs_rank"] = snapshot_rs_rank(table, main=table["tier"] == "main")
    prev["rs_rank"] = table["rs_rank"]
    scored = score_frame(table)
    prev_scored = score_frame(prev)
    scored["B_from_closed"] = prev_scored["B"] > scored["B"]
    # 1h context for the 15m trigger = last closed 1h bar (same as calibrate_fast)
    scored["ctx_X"] = prev_scored["X"]
    scored["ctx_C"] = prev_scored["C"]
    scored["F"] = score_fast(scored) if "vol_x15" in scored else 0.0
    # Backtest-style scores for short D / long Q (docs/ALTSCAN_STRATEGY_DL.md): last closed 1h bar, NO OI terms,
    # exactly how the 2021-26 study scored HOT (it had no OI history).
    bt = pd.DataFrame([r["_bt"] for r in rows], index=table.index)
    bt["rs_rank"] = snapshot_rs_rank(bt, main=table["tier"] == "main")
    for c in ("oi_chg_1h", "oi_chg_4h", "oi_chg_24h"):
        bt[c] = float("nan")
    sb = score_frame(bt, tags=False)
    scored["B_bt"], scored["X_bt"] = sb["B"], sb["X"]
    scored["chg24_bt"], scored["chg168_bt"] = bt["chg_24h"], bt["chg_168h"]
    scored["bt_bar"] = pd.Series([r["_bt_bar"] for r in rows], index=table.index)
    for k in ("B", "X"):
        scored[k] = pd.concat([scored[k], prev_scored[k]], axis=1).max(axis=1)
    by_sym = {c.symbol: c for c in coins}
    scored["sectors"] = [", ".join(by_sym[s].sectors) for s in scored.index]
    return ScanResult(scored, klines, btc, by_sym, now, time.time() - t0, errors)


def print_table(table: pd.DataFrame, top: int = 30, by: str = "X") -> None:
    cols = ["X", "A", "B", "C", "F", "close", "chg_24h", "chg_168h", "vol_x", "vol24_ratio",
            "oi_chg_4h", "oi_chg_24h", "funding", "rsi_4h", "tags"]
    t = table.sort_values(by, ascending=False).head(top)[cols].copy()
    t["funding"] = t["funding"] * 100
    with pd.option_context("display.width", 220, "display.max_columns", 30, "display.float_format", "{:,.2f}".format):
        print(t.to_string())
