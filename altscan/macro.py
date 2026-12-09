"""
Daily market state for short D / long ép short (altscan/run.py), refreshed once per UTC day, fail-soft.

  usdtd_30d  % change over 30 days of the USDT.D proxy = USDT mcap / (USDT + BTC mcap + ETH mcap), at the last
             daily close. Same proxy as the 2021-26 backtest (corr 0.998 with CoinMarketCap USDT.D).
             USDT mcap: DefiLlama; BTC/ETH: Binance daily closes; supplies approximated (only the ratio matters).
  btc_up     BTC daily close > SMA50 (from the season context when available).
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass
from typing import Optional

import pandas as pd

log = logging.getLogger("altscan")

ETH_SUPPLY = 120e6


def btc_supply(day: pd.Timestamp) -> float:
    """Rough circulating BTC (the backtest formula); a 30-day ratio barely depends on it."""
    return 18.6e6 + (pd.Timestamp(day).tz_localize(None) - pd.Timestamp("2021-01-01")).days * 450


def usdtd(usdt_mcap: float, btc: float, eth: float, day: pd.Timestamp) -> float:
    return 100 * usdt_mcap / (usdt_mcap + btc * btc_supply(day) + eth * ETH_SUPPLY)


def usdtd_change(usdt: pd.Series, btc: pd.Series, eth: pd.Series, days: int = 30) -> Optional[float]:
    """% change of the proxy between the last common daily close and `days` earlier (series indexed by UTC day)."""
    idx = lambda s: pd.Series(s.to_numpy(float), index=pd.DatetimeIndex(s.index).tz_localize(None).normalize())
    u, b, e = idx(usdt), idx(btc), idx(eth)
    common = b.index.intersection(e.index)
    if len(common) == 0:
        return None
    last = common.max()
    first = last - pd.Timedelta(days=days)
    if first not in common:
        return None
    u = u[~u.index.duplicated(keep="last")].sort_index()
    ua, ub = u.asof(first), u.asof(last)
    if any(x is None or (isinstance(x, float) and math.isnan(x)) for x in (ua, ub)):
        return None
    d0, d1 = usdtd(ua, b[first], e[first], first), usdtd(ub, b[last], e[last], last)
    return (d1 / d0 - 1) * 100


def fetch_usdt_mcap() -> pd.Series:
    from data_loaders.usdt_d import fetch_usdt_mcap_llama
    df = fetch_usdt_mcap_llama()
    return pd.Series(df["usdt_mcap"].to_numpy(float), index=pd.DatetimeIndex(df["date"]))


@dataclass
class MacroCtx:
    asof: str
    usdtd_30d: Optional[float]

    def to_json(self) -> str:
        return json.dumps(asdict(self))


class MacroCache:
    """Refresh once per UTC day; keeps the last good value (also across restarts via the store)."""

    def __init__(self):
        self.ctx: Optional[MacroCtx] = None
        self.day: Optional[str] = None

    def get(self, client, now: pd.Timestamp, store=None) -> Optional[MacroCtx]:
        day = f"{pd.Timestamp(now).tz_convert('UTC'):%Y-%m-%d}"
        if self.ctx is None and store is not None and store.get("macro_ctx"):
            try:
                self.ctx = MacroCtx(**json.loads(store.get("macro_ctx")))
                self.day = store.get("macro_day")
            except Exception:  # noqa: BLE001
                self.ctx = None
        if self.day != day:
            try:
                from altscan.seasons import _daily
                ch = usdtd_change(fetch_usdt_mcap(), _daily(client, "BTCUSDT", 40), _daily(client, "ETHUSDT", 40))
                self.ctx, self.day = MacroCtx(day, None if ch is None else round(ch, 3)), day
                if store is not None:
                    store.set("macro_ctx", self.ctx.to_json())
                    store.set("macro_day", day)
            except Exception as e:  # noqa: BLE001 — never block the scanner; retry next cycle
                log.warning("USDT.D refresh failed: %s", e)
        return self.ctx
