"""
Multi-year history for every USDT-M perpetual that ever traded (Binance Vision symbol list, so coins
delisted years ago are included): monthly 1h klines + monthly funding zips, the current month from REST.
One pickle per symbol under data/altscan/hist_vision/ (resumable).

    PYTHONPATH=. .venv/bin/python -m altscan.history_vision --start 2021-01 [--workers 32]

No OI / long-short here (only daily metrics files exist for those — too many for years of data).
"""

from __future__ import annotations

import argparse
import io
import pickle
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional

import pandas as pd
import requests

from altscan.config import DATA_DIR, EXCLUDE_BASES
from altscan.history import klines_between, funding_between
from data_loaders.binance_futures import KLINE_COLS, BinanceFutures

VDIR = DATA_DIR / "hist_vision"
LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix=data/futures/um/monthly/klines/"
KL = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/1h/{s}-1h-{m}.zip"
FU = "https://data.binance.vision/data/futures/um/monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip"
_local = threading.local()


def _sess() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.trust_env = False
    return _local.s


def vision_symbols() -> List[str]:
    out, marker = [], ""
    while True:
        r = _sess().get(LIST + (f"&marker={marker}" if marker else ""), timeout=60)
        r.raise_for_status()
        syms = re.findall(r"<Prefix>data/futures/um/monthly/klines/([^<]+)/</Prefix>", r.text)
        out += syms
        if "<IsTruncated>true" not in r.text or not syms:
            break
        marker = f"data/futures/um/monthly/klines/{syms[-1]}/"
    return sorted(set(out))


def usable(sym: str, non_coin: set) -> bool:
    """Plain XYZUSDT perpetuals of coins (no quarterlies, USDC pairs, TradFi, BTC/ETH/stables/gold)."""
    if not re.fullmatch(r"[A-Z0-9]+USDT", sym) or sym in non_coin:
        return False
    base = sym[:-4]
    return base not in EXCLUDE_BASES and base.lstrip("0123456789") not in EXCLUDE_BASES


def _zip_csv(url: str, header_cols=None) -> Optional[pd.DataFrame]:
    for attempt in range(4):
        try:
            r = _sess().get(url, timeout=60)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            time.sleep(2 * (attempt + 1))
            continue
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            data = z.read(z.namelist()[0]).decode(errors="ignore")
        has_header = not data[:1].isdigit()            # older zips have no header row
        df = pd.read_csv(io.StringIO(data), header=0 if has_header else None)
        if not has_header and header_cols:
            df.columns = header_cols[: df.shape[1]]
        return df
    return None


def month_list(start: str, end: pd.Timestamp) -> List[str]:
    return [d.strftime("%Y-%m") for d in pd.date_range(pd.Timestamp(start + "-01"), end.tz_localize(None), freq="MS")]


def fetch_symbol(sym: str, months: List[str], pool: ThreadPoolExecutor, client: BinanceFutures,
                 cur_start: pd.Timestamp, end: pd.Timestamp, trading: bool) -> dict:
    fk = {m: pool.submit(_zip_csv, KL.format(s=sym, m=m), KLINE_COLS) for m in months}
    ff = {m: pool.submit(_zip_csv, FU.format(s=sym, m=m), ["calc_time", "funding_interval_hours", "last_funding_rate"])
          for m in months}
    kls, fus = [], []
    for m in months:
        k = fk[m].result()
        if k is not None and len(k):
            k = k.rename(columns={"count": "trades", "taker_buy_volume": "taker_base",
                                  "taker_buy_quote_volume": "taker_quote"})
            kls.append(k)
        f = ff[m].result()
        if f is not None and len(f):
            fus.append(f)
    kl = pd.DataFrame(columns=["open_time", "open", "high", "low", "close", "volume", "quote_volume", "close_time"])
    if kls:
        k = pd.concat(kls, ignore_index=True)
        for c in ("open", "high", "low", "close", "volume", "quote_volume"):
            k[c] = pd.to_numeric(k[c], errors="coerce").astype("float64")
        k["open_time"] = pd.to_datetime(pd.to_numeric(k["open_time"]), unit="ms", utc=True)
        k["close_time"] = pd.to_datetime(pd.to_numeric(k["close_time"]) + 1, unit="ms", utc=True)
        kl = k[list(kl.columns)].drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
    fu = pd.DataFrame(columns=["ts", "funding"])
    if fus:
        f = pd.concat(fus, ignore_index=True)
        tcol = "calc_time" if "calc_time" in f else f.columns[0]
        rcol = "last_funding_rate" if "last_funding_rate" in f else f.columns[-1]
        fu = pd.DataFrame({"ts": pd.to_datetime(pd.to_numeric(f[tcol]), unit="ms", utc=True),
                           "funding": pd.to_numeric(f[rcol], errors="coerce")}).dropna()
    if trading:   # current (incomplete) month is not in the monthly zips yet
        k2 = klines_between(client, sym, cur_start, end)
        f2 = funding_between(client, sym, cur_start, end)
        if len(k2):
            kl = pd.concat([kl, k2]).drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
        if len(f2):
            fu = pd.concat([fu, f2]).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    return {"symbol": sym, "kl": kl, "fu": fu, "trading": trading}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2021-01")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--symbols")
    a = ap.parse_args(argv)
    end = pd.Timestamp.now(tz="UTC").floor("h")
    cur_start = end.floor("D").replace(day=1)
    months = month_list(a.start, cur_start - pd.Timedelta(days=1))
    VDIR.mkdir(parents=True, exist_ok=True)
    client = BinanceFutures(max_weight=1500)
    info = client.exchange_info()
    non_coin = {s["symbol"] for s in info["symbols"] if s.get("underlyingType", "COIN") != "COIN"
                or s.get("contractType") != "PERPETUAL"}
    trading = {s["symbol"] for s in info["symbols"] if s.get("status") == "TRADING"}
    syms = [s for s in vision_symbols() if usable(s, non_coin)]
    syms += ["BTCUSDT"]                                            # benchmark for regimes / RS
    if a.symbols:
        syms = [s for s in syms if s in set(a.symbols.split(","))]
    todo = [s for s in syms if not (VDIR / f"{s}.pkl").exists()]
    print(f"{len(syms)} symbols ({len([s for s in syms if s not in trading])} no longer trading), "
          f"{len(todo)} to fetch, months {months[0]}→{months[-1]} + current month via REST", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as pool, ThreadPoolExecutor(max_workers=4) as outer:
        futs = {outer.submit(fetch_symbol, s, months, pool, client, cur_start, end, s in trading): s for s in todo}
        for i, f in enumerate(as_completed(futs), 1):
            s = futs[f]
            try:
                d = f.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {s}: ERROR {str(e)[:150]}", flush=True)
                continue
            (VDIR / f"{s}.pkl").write_bytes(pickle.dumps(d))
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} · {time.time() - t0:.0f}s · {s}: {len(d['kl'])} bars "
                      f"{d['kl']['open_time'].min() if len(d['kl']) else '-'} → {d['kl']['open_time'].max() if len(d['kl']) else '-'}",
                      flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
