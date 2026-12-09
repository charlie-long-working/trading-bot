"""
Download months of history for every USDT-M COIN perpetual, delisted ones included (no survivorship):
1h klines + funding (REST) and Binance Vision daily `metrics` (5-min OI and long/short ratios),
resampled to 1h. One pickle per symbol under data/altscan/hist/ — re-running resumes.

    PYTHONPATH=. .venv/bin/python -m altscan.history --start 2026-06-01 [--end 2026-12-06] [--workers 24]

Metrics columns → hourly (last 5-min point in the hour, stamped at the hour end):
  oi        sum_open_interest (contracts)
  ls_acc    count_long_short_ratio            (all accounts long/short)
  top_acc   count_toptrader_long_short_ratio  (top-trader accounts)
  top_pos   sum_toptrader_long_short_ratio    (top-trader positions)
  taker     sum_taker_long_short_vol_ratio    (taker buy/sell volume; hourly mean of the 5-min values)
"""

from __future__ import annotations

import argparse
import io
import pickle
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests

from altscan.config import DATA_DIR, EXCLUDE_BASES, GENERIC_SECTORS
from data_loaders.binance_futures import BinanceFutures, klines_to_df

HIST_DIR = DATA_DIR / "hist"
VISION = "https://data.binance.vision/data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
_local = threading.local()


def _session() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.trust_env = False
    return _local.s


def hist_universe(info: dict, start: pd.Timestamp, end: pd.Timestamp) -> List[dict]:
    """Every COIN perpetual USDT contract (trading or since delisted) alive during [start, end]."""
    out = []
    for s in info["symbols"]:
        if (s.get("contractType") != "PERPETUAL" or s.get("quoteAsset") != "USDT"
                or s.get("underlyingType", "COIN") != "COIN" or s.get("status") not in ("TRADING", "SETTLING")):
            continue
        base = s.get("baseAsset", "")
        if base in EXCLUDE_BASES or base.lstrip("0123456789") in EXCLUDE_BASES:
            continue
        onboard = pd.Timestamp(int(s.get("onboardDate") or 0), unit="ms", tz="UTC")
        delivery = pd.Timestamp(min(int(s.get("deliveryDate") or 4e12), 4102444800000), unit="ms", tz="UTC")
        if onboard >= end or delivery <= start:
            continue
        out.append({"symbol": s["symbol"], "status": s["status"], "onboard": onboard, "delivery": delivery,
                    "sectors": [t for t in (s.get("underlyingSubType") or []) if t not in GENERIC_SECTORS]})
    return out


def klines_between(c: BinanceFutures, sym: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    frames, t = [], int(start.value // 10**6)
    end_ms = int(end.value // 10**6)
    while t < end_ms:
        raw = c.get("/fapi/v1/klines", {"symbol": sym, "interval": "1h", "startTime": t, "endTime": end_ms,
                                        "limit": 1500}, weight=10)
        df = klines_to_df(raw)
        if df.empty:
            break
        frames.append(df)
        t = int(df["open_time"].iloc[-1].value // 10**6) + 3_600_000
        if len(df) < 1500:
            break
    if not frames:
        return klines_to_df([])
    return pd.concat(frames).drop_duplicates("open_time").reset_index(drop=True)


def funding_between(c: BinanceFutures, sym: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    frames, t = [], int(start.value // 10**6)
    end_ms = int(end.value // 10**6)
    while t < end_ms:
        raw = c.get("/fapi/v1/fundingRate", {"symbol": sym, "startTime": t, "endTime": end_ms, "limit": 1000})
        if not raw:
            break
        df = pd.DataFrame(raw)
        frames.append(pd.DataFrame({"ts": pd.to_datetime(df["fundingTime"].astype("int64"), unit="ms", utc=True),
                                    "funding": df["fundingRate"].astype(float)}))
        t = int(df["fundingTime"].iloc[-1]) + 1
        if len(raw) < 1000:
            break
    if not frames:
        return pd.DataFrame(columns=["ts", "funding"])
    return pd.concat(frames).drop_duplicates("ts").reset_index(drop=True)


def metrics_day(sym: str, day: str) -> Optional[pd.DataFrame]:
    for attempt in range(3):
        try:
            r = _session().get(VISION.format(s=sym, d=day), timeout=30)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            time.sleep(2 * (attempt + 1))
            continue
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            with z.open(z.namelist()[0]) as f:
                return pd.read_csv(f)
    return None


def metrics_hourly(frames: List[pd.DataFrame]) -> pd.DataFrame:
    cols = ["ts", "oi", "ls_acc", "top_acc", "top_pos", "taker"]
    frames = [f for f in frames if f is not None and len(f)]
    if not frames:
        return pd.DataFrame(columns=cols)
    m = pd.concat(frames, ignore_index=True)
    m["ts"] = pd.to_datetime(m["create_time"], utc=True)
    m = m.sort_values("ts").drop_duplicates("ts").set_index("ts")
    num = {"sum_open_interest": "oi", "count_long_short_ratio": "ls_acc", "count_toptrader_long_short_ratio": "top_acc",
           "sum_toptrader_long_short_ratio": "top_pos", "sum_taker_long_short_vol_ratio": "taker"}
    m = m[list(num)].apply(pd.to_numeric, errors="coerce").rename(columns=num)
    g = m.resample("1h", label="right", closed="left")
    h = g[["oi", "ls_acc", "top_acc", "top_pos"]].last()
    h["taker"] = g["taker"].mean()
    return h.dropna(subset=["oi"]).reset_index()


def fetch_symbol(c: BinanceFutures, u: dict, start: pd.Timestamp, end: pd.Timestamp, pool: ThreadPoolExecutor) -> dict:
    s0, s1 = max(start, u["onboard"].floor("D")), min(end, u["delivery"])
    days = [d.strftime("%Y-%m-%d") for d in pd.date_range(s0.floor("D"), s1.floor("D"), freq="D")]
    futs = [pool.submit(metrics_day, u["symbol"], d) for d in days]
    kl = klines_between(c, u["symbol"], s0, s1)
    fu = funding_between(c, u["symbol"], s0 - pd.Timedelta(days=1), s1)
    met = metrics_hourly([f.result() for f in futs])
    return {**u, "kl": kl, "fu": fu, "met": met, "start": s0, "end": s1}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2026-06-01")
    ap.add_argument("--end", default=None, help="default: now (UTC, hour floor)")
    ap.add_argument("--workers", type=int, default=24, help="parallel Binance Vision downloads")
    ap.add_argument("--symbols", help="comma list (debug)")
    a = ap.parse_args(argv)
    start = pd.Timestamp(a.start, tz="UTC")
    end = pd.Timestamp(a.end, tz="UTC") if a.end else pd.Timestamp.now(tz="UTC").floor("h")
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    c = BinanceFutures(max_weight=1500)
    uni = hist_universe(c.exchange_info(), start, end)
    if a.symbols:
        want = set(a.symbols.split(","))
        uni = [u for u in uni if u["symbol"] in want]
    todo = [u for u in uni if not (HIST_DIR / f"{u['symbol']}.pkl").exists()]
    print(f"universe {len(uni)} symbols ({sum(u['status'] != 'TRADING' for u in uni)} delisted), "
          f"{len(todo)} to fetch, {start:%Y-%m-%d} → {end:%Y-%m-%d %H:%M}", flush=True)
    (HIST_DIR / "_universe.pkl").write_bytes(pickle.dumps({"universe": uni, "start": start, "end": end}))
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as pool, ThreadPoolExecutor(max_workers=3) as outer:
        futs = {outer.submit(fetch_symbol, c, u, start, end, pool): u["symbol"] for u in todo}
        for i, f in enumerate(as_completed(futs), 1):
            sym = futs[f]
            try:
                d = f.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {sym}: ERROR {str(e)[:150]}", flush=True)
                continue
            (HIST_DIR / f"{sym}.pkl").write_bytes(pickle.dumps(d))
            if i % 20 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} done · {time.time() - t0:.0f}s · last {sym}: {len(d['kl'])} bars, "
                      f"{len(d['met'])} metric hours, {c.requests} REST req", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
