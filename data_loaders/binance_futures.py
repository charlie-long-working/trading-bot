"""
Binance USD-M futures public REST client for multi-symbol scanning (altscan).

Bulk endpoints (one call for every symbol): exchangeInfo, ticker/24hr, premiumIndex.
Per-symbol: klines, openInterestHist, fundingRate.

Rate limiting: tracks the X-MBX-USED-WEIGHT-1M header and sleeps to the next minute
when it nears `max_weight`; 429 → honour Retry-After; 418/451/403 → BinanceBlocked
(IP ban or geo-block: US IPs such as GitHub Actions get 451 — run from a non-US host).
No API key needed.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, Iterable, List, Optional

import pandas as pd
import requests

BASE = "https://fapi.binance.com"

KLINE_COLS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time",
    "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
]


class BinanceBlocked(RuntimeError):
    """418 (IP ban), 451 (geo-block) or 403 — retrying will not help."""


def _kline_weight(limit: int) -> int:
    return 1 if limit < 100 else 2 if limit < 500 else 5 if limit <= 1000 else 10


class BinanceFutures:
    def __init__(self, session: Optional[requests.Session] = None, max_weight: int = 1800,
                 timeout: float = 15.0, retries: int = 4):
        self.s = session or requests.Session()
        self.s.trust_env = False  # ignore system proxies (same as oi_history._get)
        self.max_weight = max_weight
        self.timeout = timeout
        self.retries = retries
        self._lock = threading.Lock()
        self.used_weight = 0
        self.requests = 0

    # ------------------------------------------------------------------ core
    def _throttle(self, weight: int) -> None:
        with self._lock:
            if self.used_weight + weight <= self.max_weight:
                self.used_weight += weight  # optimistic; header corrects it
                return
            wait = 61 - (time.time() % 60)
        time.sleep(wait)
        with self._lock:
            self.used_weight = weight

    def get(self, path: str, params: Optional[dict] = None, weight: int = 1):
        url = BASE + path
        last_err: Optional[str] = None
        for attempt in range(self.retries):
            self._throttle(weight)
            try:
                r = self.s.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                last_err = str(e)
                time.sleep(1.5 * (attempt + 1))
                continue
            self.requests += 1
            used = r.headers.get("X-MBX-USED-WEIGHT-1M")
            if used and used.isdigit():
                with self._lock:
                    self.used_weight = int(used)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (403, 418, 451):
                raise BinanceBlocked(f"{r.status_code} {path}: {r.text[:200]}")
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", 30)))
                continue
            last_err = f"{r.status_code} {path}: {r.text[:200]}"
            if r.status_code == 400:
                break  # bad symbol / params: no point retrying
            time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(last_err or f"GET {path} failed")

    # ------------------------------------------------------------------ bulk
    def exchange_info(self) -> dict:
        return self.get("/fapi/v1/exchangeInfo", weight=1)

    def tickers_24h(self) -> List[dict]:
        return self.get("/fapi/v1/ticker/24hr", weight=40)

    def premium_index(self) -> List[dict]:
        return self.get("/fapi/v1/premiumIndex", weight=10)

    def ping(self) -> bool:
        self.get("/fapi/v1/ping")
        return True

    # ------------------------------------------------------------------ per symbol
    def klines(self, symbol: str, interval: str = "1h", limit: int = 499,
               end_time: Optional[int] = None, start_time: Optional[int] = None) -> pd.DataFrame:
        p = {"symbol": symbol, "interval": interval, "limit": limit}
        if end_time is not None:
            p["endTime"] = int(end_time)
        if start_time is not None:
            p["startTime"] = int(start_time)
        raw = self.get("/fapi/v1/klines", p, weight=_kline_weight(limit))
        return klines_to_df(raw)

    def oi_hist(self, symbol: str, period: str = "1h", limit: int = 72,
                end_time: Optional[int] = None, start_time: Optional[int] = None) -> pd.DataFrame:
        """Open interest history (Binance keeps only the last 30 days). limit ≤ 500."""
        p = {"symbol": symbol, "period": period, "limit": min(limit, 500)}
        if end_time is not None:
            p["endTime"] = int(end_time)
        if start_time is not None:
            p["startTime"] = int(start_time)
        raw = self.get("/futures/data/openInterestHist", p, weight=1)
        return oi_to_df(raw)

    LS_ENDPOINTS = {"ls_acc": "/futures/data/globalLongShortAccountRatio",
                    "top_acc": "/futures/data/topLongShortAccountRatio",
                    "top_pos": "/futures/data/topLongShortPositionRatio"}

    def ls_ratios(self, symbol: str, period: str = "1h") -> Dict[str, float]:
        """Latest long/short ratios: all accounts, top-trader accounts, top-trader positions (3 requests)."""
        out: Dict[str, float] = {}
        for key, path in self.LS_ENDPOINTS.items():
            raw = self.get(path, {"symbol": symbol, "period": period, "limit": 1}, weight=1)
            if raw:
                out[key] = float(raw[-1]["longShortRatio"])
        return out

    def taker_ratio(self, symbol: str, period: str = "5m", limit: int = 12) -> Optional[float]:
        """Mean taker buy/sell volume ratio over the last `limit` periods (default: the last hour of 5m points)."""
        raw = self.get("/futures/data/takerlongshortRatio", {"symbol": symbol, "period": period, "limit": limit},
                       weight=1)
        vals = [float(r["buySellRatio"]) for r in raw or [] if r.get("buySellRatio") not in (None, "")]
        return sum(vals) / len(vals) if vals else None

    def oi_hist_range(self, symbol: str, hours: int = 720, period: str = "1h") -> pd.DataFrame:
        """Up to 30 days of OI history (`hours` worth of `period` points), paging backwards 500 at a time."""
        per_hour = {"5m": 12, "15m": 4, "30m": 2, "1h": 1}.get(period, 1)
        frames, end = [], None
        left = hours * per_hour
        while left > 0:
            df = self.oi_hist(symbol, period, min(left, 500), end_time=end)
            if df.empty:
                break
            frames.append(df)
            left -= len(df)
            end = int(df["ts"].iloc[0].value // 10**6) - 1
            if len(df) < 2:
                break
        if not frames:
            return oi_to_df([])
        return pd.concat(frames).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)

    def klines_range(self, symbol: str, interval: str, bars: int) -> pd.DataFrame:
        """Last `bars` klines, paging backwards 1000 at a time (weight 5 per page)."""
        frames, end, left = [], None, bars
        while left > 0:
            df = self.klines(symbol, interval, min(left, 1000), end_time=end)
            if df.empty:
                break
            frames.append(df)
            left -= len(df)
            end = int(df["open_time"].iloc[0].value // 10**6) - 1
            if len(df) < 2:
                break
        if not frames:
            return klines_to_df([])
        return pd.concat(frames).drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)

    def funding_hist(self, symbol: str, start_time: int, limit: int = 1000) -> pd.DataFrame:
        raw = self.get("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": int(start_time), "limit": limit})
        if not raw:
            return pd.DataFrame(columns=["ts", "funding"])
        df = pd.DataFrame(raw)
        return pd.DataFrame({
            "ts": pd.to_datetime(df["fundingTime"].astype("int64"), unit="ms", utc=True),
            "funding": df["fundingRate"].astype(float),
        })


def klines_to_df(raw: list) -> pd.DataFrame:
    df = pd.DataFrame(raw, columns=KLINE_COLS)
    if df.empty:
        return pd.DataFrame(columns=["open_time", "open", "high", "low", "close", "volume", "quote_volume", "close_time"])
    for c in ("open", "high", "low", "close", "volume", "quote_volume"):
        df[c] = df[c].astype(float)
    df["open_time"] = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"].astype("int64") + 1, unit="ms", utc=True)
    return df[["open_time", "open", "high", "low", "close", "volume", "quote_volume", "close_time"]]


def oi_to_df(raw: list) -> pd.DataFrame:
    if not raw:
        return pd.DataFrame(columns=["ts", "oi", "oi_value"])
    df = pd.DataFrame(raw)
    return pd.DataFrame({
        "ts": pd.to_datetime(df["timestamp"].astype("int64"), unit="ms", utc=True),
        "oi": df["sumOpenInterest"].astype(float),
        "oi_value": df["sumOpenInterestValue"].astype(float),
    })


def fetch_many(symbols: Iterable[str], fn: Callable[[str], object], workers: int = 8,
               on_error: Optional[Callable[[str, Exception], None]] = None) -> Dict[str, object]:
    """Run fn(symbol) in a thread pool. BinanceBlocked aborts everything; other errors skip the symbol."""
    out: Dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, s): s for s in symbols}
        for f in as_completed(futs):
            s = futs[f]
            try:
                out[s] = f.result()
            except BinanceBlocked:
                for other in futs:
                    other.cancel()
                raise
            except Exception as e:  # noqa: BLE001 — one bad symbol must not kill the scan
                if on_error:
                    on_error(s, e)
    return out
