"""
Quant lab — hourly panel of every Binance USDT-M perp (2021 → now) for strategy research.

    PYTHONPATH=. .venv/bin/python -m altscan.lab_panel        # builds data/altscan/lab_panel.pkl

Matrices (index = UTC hour, columns = symbol, float32):
  close, high, low, qv (quote volume $), fund (funding rate charged at that hour, 0 elsewhere).
BTC and ETH are kept (benchmarks / tradable); stablecoins, gold and non-coin tickers are dropped.
Source: data/altscan/hist_vision/*.pkl (altscan.history_vision).
"""

from __future__ import annotations

import pickle
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from altscan.config import DATA_DIR, STABLE_BASES

SRC = DATA_DIR / "hist_vision"
OUT = DATA_DIR / "lab_panel.pkl"
DROP = STABLE_BASES | {"XAUT", "PAXG", "WBTC", "BTCST", "BTCDOM", "DEFI", "BLUEBIRD", "FOOTBALL"}


def _one(path: Path):
    d = pd.read_pickle(path)
    kl = d["kl"]
    if kl is None or len(kl) < 24 * 30:
        return None
    k = kl.drop_duplicates("open_time").set_index("open_time").sort_index()
    k.index = pd.DatetimeIndex(k.index).tz_convert("UTC")
    f = d.get("fu")
    fs = None
    if f is not None and len(f):
        f = f.copy()
        f["h"] = pd.DatetimeIndex(f["ts"]).tz_convert("UTC").floor("h")
        fs = f.groupby("h")["funding"].sum().astype("float32")
    return d["symbol"], k[["close", "high", "low", "quote_volume"]].astype("float32"), fs


def build() -> dict:
    files = sorted(SRC.glob("*.pkl"))
    keep = [p for p in files if p.stem.endswith("USDT") and p.stem[:-4] not in DROP]
    with ProcessPoolExecutor(8) as ex:
        res = [r for r in ex.map(_one, keep, chunksize=8) if r is not None]
    end = max(r[1].index.max() for r in res).tz_convert("UTC")
    idx = pd.date_range(pd.Timestamp("2021-01-01", tz="UTC"), end, freq="h")
    cols = [r[0] for r in res]
    M = {}
    for name, src in (("close", "close"), ("high", "high"), ("low", "low"), ("qv", "quote_volume")):
        M[name] = pd.DataFrame({r[0]: r[1][src] for r in res}).reindex(idx).astype("float32")[cols]
    fund = pd.DataFrame({r[0]: r[2] for r in res if r[2] is not None}).reindex(idx).astype("float32")
    M["fund"] = fund.reindex(columns=cols).fillna(0.0).astype("float32")
    return M


def load() -> dict:
    with open(OUT, "rb") as fh:
        return pickle.load(fh)


if __name__ == "__main__":
    M = build()
    with open(OUT, "wb") as fh:
        pickle.dump(M, fh, protocol=pickle.HIGHEST_PROTOCOL)
    print({k: v.shape for k, v in M.items()}, M["close"].index[[0, -1]])
