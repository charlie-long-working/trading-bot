"""
Calibrate the 15m trigger (score F) on the last ~30 days, with 1h context from calibrate.py.

    PYTHONPATH=. .venv/bin/python -m altscan.calibrate_fast [--refresh] [--out docs/ALTSCAN_CALIBRATION_15M.md]

Entry = 15m close; outcome = +win_pct% before −loss_pct% within horizon_h hours (same as 1h).
Context per 15m bar = X / C of the last 1h bar that had closed by then (as live does).
Compares candidate F rules with the current 1h HOT rule and the union of both.
"""

from __future__ import annotations

import argparse
import pickle
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from altscan import calibrate as c1
from altscan.config import CFG, DATA_DIR, Config
from altscan.features import fast_features
from altscan.score import hot_kind, score_fast
from altscan.universe import build_universe
from data_loaders.binance_futures import BinanceFutures, fetch_many

CACHE15 = DATA_DIR / "calib15_raw.pkl"


def download15(client: BinanceFutures, cfg: Config, symbols: List[str]) -> dict:
    def one(sym: str):
        kl = client.klines_range(sym, "15m", 30 * 96 + 300)
        oi = client.oi_hist_range(sym, 720, period="15m")
        return kl, oi

    errors: Dict[str, str] = {}
    raw = fetch_many(symbols, one, workers=3, on_error=lambda s, e: errors.__setitem__(s, str(e)[:120]))
    return {"fetched": pd.Timestamp.now(tz="UTC"), "raw": raw, "errors": errors}


def build_fast_panel(d15: dict, p1: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    now = d15["fetched"]
    ctx = p1[["symbol", "open_time", "X", "C", "chg_24h"]].copy()
    ctx["ctx_at"] = ctx["open_time"] + pd.Timedelta(hours=1)      # 1h bar is known at its close
    ctx = ctx.rename(columns={"X": "ctx_X", "C": "ctx_C"}).sort_values("ctx_at")
    rows = []
    for sym, (kl, oi) in d15["raw"].items():
        if len(kl) < 600 or oi is None or len(oi) < 200:
            continue
        f = fast_features(kl, oi, now=now)
        f = f[f["closed"]].dropna(subset=["vol_x15", "oi15_chg_1h", "dist15_hi72"])
        k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time").reindex(f.index)
        o = c1.outcomes(k["high"].to_numpy(float), k["low"].to_numpy(float), k["close"].to_numpy(float),
                        cfg.horizon_h * 4, cfg.win_pct, cfg.loss_pct, bars_per_hour=4)
        o.index = f.index
        f = f.join(o)
        f["F"] = score_fast(f)
        f["symbol"] = sym
        f = f.reset_index().rename(columns={"index": "open_time"})
        f["at"] = f["avail"]
        cs = ctx[ctx["symbol"] == sym].drop(columns=["symbol", "open_time"])
        if cs.empty:
            continue
        f = pd.merge_asof(f.sort_values("at"), cs, left_on="at", right_on="ctx_at",
                          direction="backward", tolerance=pd.Timedelta(hours=2))
        rows.append(f)
    p = pd.concat(rows, ignore_index=True)
    p["chg_24h"] = p["chg_24h"].fillna(p["chg_24h_15"])
    return p


def rule_stats(p: pd.DataFrame, mask: pd.Series, cfg: Config) -> dict:
    q = p[mask.to_numpy()].copy()
    q["hit"] = 1.0
    ev, days = c1.simulate_alerts(q.assign(open_time=q["open_time"]), "hit", 1, cfg.cooldown_h)
    days = (p["open_time"].max() - p["open_time"].min()).total_seconds() / 86400
    d = ev.dropna(subset=["win"])
    if d.empty:
        return {"tín hiệu/ngày": round(len(ev) / days, 1), "n": 0}
    w, l = d["win"].mean() * 100, d["loss"].mean() * 100
    return {"tín hiệu/ngày": round(len(ev) / days, 1), "n": len(d), "win%": round(w, 1), "loss%": round(l, 1),
            "EV%": round(w * cfg.win_pct / 100 - l * cfg.loss_pct / 100, 2),
            "max_up_med": round(d["max_up"].median(), 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out", default="docs/ALTSCAN_CALIBRATION_15M.md")
    a = ap.parse_args(argv)
    cfg = CFG
    client = BinanceFutures()

    # 1h data/panel for context (refresh if missing or older than 3h)
    if a.refresh or not c1.CACHE.exists() or \
            pd.Timestamp.now(tz="UTC") - pickle.loads(c1.CACHE.read_bytes())["fetched"] > pd.Timedelta(hours=3):
        t0 = time.time()
        d1 = c1.download(client, cfg)
        c1.CACHE.parent.mkdir(parents=True, exist_ok=True)
        c1.CACHE.write_bytes(pickle.dumps(d1))
        print(f"1h data: {len(d1['raw'])} symbols in {time.time() - t0:.0f}s")
    else:
        d1 = pickle.loads(c1.CACHE.read_bytes())
    p1 = c1.build_panel(d1, cfg)
    p1 = p1[p1["tier"] == "main"]

    if a.refresh or not CACHE15.exists():
        t0 = time.time()
        syms = [c.symbol for c in d1["coins"] if getattr(c, "tier", "main") == "main"]
        d15 = download15(client, cfg, syms)
        CACHE15.write_bytes(pickle.dumps(d15))
        print(f"15m data: {len(d15['raw'])} symbols in {time.time() - t0:.0f}s, errors {len(d15['errors'])}")
    else:
        d15 = pickle.loads(CACHE15.read_bytes())

    p = build_fast_panel(d15, p1, cfg)
    base = p.dropna(subset=["win"])
    bw, bl = base["win"].mean() * 100, base["loss"].mean() * 100

    rows = []
    for th in (70, 75, 80, 85, 90, 95):
        f = p["F"] >= th
        not_run = p["chg_24h"].fillna(0) < cfg.hot_breakout_max_chg24
        for name, ctx in (("không lọc 1h", pd.Series(True, index=p.index)),
                          ("X1h≥40", p["ctx_X"] >= 40), ("X1h≥50", p["ctx_X"] >= 50),
                          ("C1h≥60", p["ctx_C"] >= 60),
                          ("X1h≥50 hoặc C1h≥60", (p["ctx_X"] >= 50) | (p["ctx_C"] >= 60)),
                          ("X1h≥40 hoặc C1h≥70", (p["ctx_X"] >= 40) | (p["ctx_C"] >= 70))):
            rows.append({"F≥": th, "bối cảnh 1h": name, **rule_stats(p, f & not_run & ctx, cfg)})
    tt = pd.DataFrame(rows)

    # 1h HOT rule on the same 15m rows (context columns) for comparison
    oneh = (p["ctx_X"] >= (cfg.hot_combo or 999))
    cur = {"quy tắc": f"1h hiện tại (X≥{cfg.hot_combo:g}, xấp xỉ trên nến 15m)", **rule_stats(p, oneh, cfg)}

    ok = tt[(tt["tín hiệu/ngày"] <= 6) & (tt["n"] >= 30)].sort_values("EV%", ascending=False)
    best = ok.iloc[0].to_dict() if len(ok) else None
    span = f"{p['open_time'].min():%Y-%m-%d} → {p['open_time'].max():%Y-%m-%d}"
    out = [
        "# Altscan — hiệu chỉnh trigger nến 15m (điểm F)", "",
        f"Dữ liệu: {p['symbol'].nunique()} coin, {len(p):,} nến 15m, {span} (UTC). Tạo bởi `python -m altscan.calibrate_fast`.",
        "",
        f"Thắng = +{cfg.win_pct:g}% trước −{cfg.loss_pct:g}% trong {cfg.horizon_h}h, vào ở giá đóng nến 15m. "
        f"**Nền: win {bw:.1f}%, loss {bl:.1f}%, EV {bw * cfg.win_pct / 100 - bl * cfg.loss_pct / 100:+.2f}%.**",
        "", "F = phá đỉnh 72h/24h trên nến 15m đóng + volume 15m × + OI 1h ↑ + nến đóng gần đỉnh. "
        "Bối cảnh = X/C của nến 1h đã đóng gần nhất. Cooldown 6h/coin. Bỏ coin đã +30%/24h.", "",
        c1._md(tt), "",
        "So sánh: " + ", ".join(f"{k} {v}" for k, v in cur.items()), "",
        f"Gợi ý (≤6 tín hiệu/ngày, ≥30 mẫu, EV cao nhất): **{best if best else 'không có'}**", "",
        "In-sample, chưa tính phí/trượt giá. Hiệu quả thật đo bằng tracker live (kind F).", "",
    ]
    Path(a.out).write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))
    p.to_pickle(DATA_DIR / "calib15_panel.pkl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
