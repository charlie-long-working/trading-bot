"""
Replay the scorer over the last ~30 days (Binance keeps 30 days of OI history) for the
current universe and measure what happened after each score level.

    PYTHONPATH=. .venv/bin/python -m altscan.calibrate [--refresh] [--out docs/ALTSCAN_CALIBRATION.md]

Outcome per coin-hour (entry = 1h close): "win" = high reaches +win_pct% before low hits
−loss_pct% within horizon_h hours (same-bar touch of both counts as a loss).

Biases to keep in mind: universe = today's liquid coins (survivorship), one ~4-week
market regime, entry at bar close with no slippage. Use the *relative* lift vs the
baseline to pick thresholds, not the absolute win rate.
"""

from __future__ import annotations

import argparse
import pickle
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from altscan.config import CFG, DATA_DIR, Config
from altscan.features import RS_WEIGHTS, add_btc_context, hourly_features, rs_rank_tiered
from altscan.score import hot_kind, score_frame
from altscan.universe import build_universe
from data_loaders.binance_futures import BinanceFutures, fetch_many

CACHE = DATA_DIR / "calib_raw.pkl"


def download(client: BinanceFutures, cfg: Config) -> dict:
    info = client.exchange_info()
    coins = build_universe(info, client.tickers_24h(), cfg)
    start_ms = int((time.time() - 45 * 86400) * 1000)

    def one(sym: str):
        kl = client.klines(sym, "1h", 1000)
        if sym == "BTCUSDT":
            return kl, None, None
        oi = client.oi_hist_range(sym, 720)
        fu = client.funding_hist(sym, start_ms)
        return kl, oi, fu

    errors: Dict[str, str] = {}
    raw = fetch_many([c.symbol for c in coins] + ["BTCUSDT"], one, workers=4,
                     on_error=lambda s, e: errors.__setitem__(s, str(e)[:120]))
    return {"fetched": pd.Timestamp.now(tz="UTC"), "raw": raw, "coins": coins, "errors": errors}


def outcomes(high: np.ndarray, low: np.ndarray, close: np.ndarray, horizon: int,
             win: float, loss: float, bars_per_hour: int = 1) -> pd.DataFrame:
    """Forward stats for each bar t using bars t+1..t+horizon bars (NaN where incomplete).
    `horizon` is in bars; ret_24h/ret_72h use `bars_per_hour` (4 for 15m bars)."""
    n = len(close)
    res = {k: np.full(n, np.nan) for k in ("max_up", "max_dn", "ret_24h", "ret_72h", "win", "loss")}
    m = n - horizon
    if m <= 0:
        return pd.DataFrame(res)
    hw = sliding_window_view(high[1:], horizon)[:m]
    lw = sliding_window_view(low[1:], horizon)[:m]
    c = close[:m, None]
    up = hw / c - 1
    dn = lw / c - 1
    res["max_up"][:m] = up.max(axis=1) * 100
    res["max_dn"][:m] = dn.min(axis=1) * 100
    for key, hrs in (("ret_24h", 24), ("ret_72h", 72)):
        k = hrs * bars_per_hour
        if n > k:
            res[key][: n - k] = (close[k:] / close[: n - k] - 1) * 100
    hit_up = up >= win / 100
    hit_dn = dn <= -loss / 100
    first_up = np.where(hit_up.any(axis=1), hit_up.argmax(axis=1), horizon + 1)
    first_dn = np.where(hit_dn.any(axis=1), hit_dn.argmax(axis=1), horizon + 1)
    res["win"][:m] = (first_up < first_dn).astype(float)
    res["loss"][:m] = (first_dn <= first_up) & (first_dn <= horizon)
    return pd.DataFrame(res)


def build_panel(data: dict, cfg: Config) -> pd.DataFrame:
    now = data["fetched"]
    raw = data["raw"]
    btc = hourly_features(raw["BTCUSDT"][0], now=now)
    feats: Dict[str, pd.DataFrame] = {}
    for c in data["coins"]:
        if c.symbol not in raw:
            continue
        kl, oi, fu = raw[c.symbol]
        if len(kl) < 400 or oi is None or len(oi) < 100:
            continue
        f = add_btc_context(hourly_features(kl, oi, fu, now=now), btc)
        f = f[f["closed"]]
        k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time").reindex(f.index)
        o = outcomes(k["high"].to_numpy(float), k["low"].to_numpy(float), k["close"].to_numpy(float),
                     cfg.horizon_h, cfg.win_pct, cfg.loss_pct)
        o.index = f.index
        feats[c.symbol] = f.join(o)
    tier = {c.symbol: getattr(c, "tier", "main") for c in data["coins"]}
    rs = {k: pd.DataFrame({s: f[k] for s, f in feats.items()}) for k in RS_WEIGHTS}
    rank = rs_rank_tiered(rs, [s for s in feats if tier.get(s) == "main"])
    rows = []
    for s, f in feats.items():
        f = f.copy()
        f["rs_rank"] = rank[s].reindex(f.index)
        f = f.dropna(subset=["oi_chg_24h", "bbw_pct", "vol24_ratio", "rsi_4h", "ema50_4h"])
        sc = score_frame(f)
        sc["symbol"] = s
        sc["tier"] = tier.get(s, "main")
        rows.append(sc)
    return pd.concat(rows).reset_index().rename(columns={"index": "open_time"})


def bucket_table(p: pd.DataFrame, col: str, bins: List[float]) -> pd.DataFrame:
    d = p.dropna(subset=["win"])
    cut = pd.cut(d[col], bins, right=False)
    g = d.groupby(cut, observed=True)
    return pd.DataFrame({
        "n": g.size(),
        "win%": g["win"].mean() * 100,
        "loss%": g["loss"].mean() * 100,
        "max_up_med": g["max_up"].median(),
        "ret24_med": g["ret_24h"].median(),
        "ret72_med": g["ret_72h"].median(),
    }).round(1)


def simulate_alerts(p: pd.DataFrame, col: str, th: float, cooldown_h: float) -> Tuple[pd.DataFrame, float]:
    """Events where score ≥ th, at most one per symbol per cooldown. Returns (events, days)."""
    d = p[p[col] >= th].sort_values(["symbol", "open_time"])
    keep = []
    for s, g in d.groupby("symbol"):
        last = None
        for i, t in zip(g.index, g["open_time"]):
            if last is None or (t - last) >= pd.Timedelta(hours=cooldown_h):
                keep.append(i)
                last = t
    days = (p["open_time"].max() - p["open_time"].min()).total_seconds() / 86400
    return d.loc[keep], max(days, 1e-9)


def threshold_table(p: pd.DataFrame, col: str, ths: List[float], cfg: Config) -> pd.DataFrame:
    out = []
    for th in ths:
        ev, days = simulate_alerts(p, col, th, cfg.cooldown_h)
        done = ev.dropna(subset=["win"])
        out.append({
            "ngưỡng": th, "tín hiệu/ngày": round(len(ev) / days, 1), "n (đủ 72h)": len(done),
            "win%": round(done["win"].mean() * 100, 1) if len(done) else np.nan,
            "loss%": round(done["loss"].mean() * 100, 1) if len(done) else np.nan,
            "max_up_med": round(done["max_up"].median(), 1) if len(done) else np.nan,
            "ret24_med": round(done["ret_24h"].median(), 1) if len(done) else np.nan,
        })
    return pd.DataFrame(out)


def suggest(tt: pd.DataFrame, base_win: float, max_per_day: float, min_n: int = 15) -> float | None:
    """Lowest threshold with ≤ max_per_day alerts, ≥ min_n samples and win% ≥ 1.5× baseline."""
    ok = tt[(tt["tín hiệu/ngày"] <= max_per_day) & (tt["n (đủ 72h)"] >= min_n) & (tt["win%"] >= 1.5 * base_win)]
    return None if ok.empty else float(ok["ngưỡng"].iloc[0])


def policy_stats(p: pd.DataFrame, cfg: Config) -> dict:
    q = p.copy()
    q["hot"] = (hot_kind(q, cfg) != "").astype(float)
    ev, days = simulate_alerts(q, "hot", 1, cfg.cooldown_h)
    d = ev.dropna(subset=["win"])
    w, l = d["win"].mean() * 100, d["loss"].mean() * 100
    return {"per_day": len(ev) / days, "n": len(d), "win": w, "loss": l,
            "ev": w * cfg.win_pct / 100 - l * cfg.loss_pct / 100, "max_up_med": d["max_up"].median()}


def policy_section(p: pd.DataFrame, cfg: Config) -> List[str]:
    """Stats of the live HOT rule (score.hot_kind with current Config), whole window + two halves."""
    mid = p["open_time"].min() + (p["open_time"].max() - p["open_time"].min()) / 2
    rows = []
    for name, part in (("Cả giai đoạn", p), ("Nửa đầu", p[p["open_time"] < mid]), ("Nửa sau", p[p["open_time"] >= mid])):
        b = part.dropna(subset=["win"])
        bw, bl = b["win"].mean() * 100, b["loss"].mean() * 100
        s = policy_stats(part, cfg)
        rows.append({"giai đoạn": name, "HOT/ngày": round(s["per_day"], 1), "n": s["n"],
                     "win%": round(s["win"], 1), "loss%": round(s["loss"], 1), "EV%/lệnh": round(s["ev"], 2),
                     "nền win%": round(bw, 1), "nền EV%": round(bw * cfg.win_pct / 100 - bl * cfg.loss_pct / 100, 2)})
    rule = []
    if cfg.hot_breakout is not None:
        rule.append(f"B ≥ {cfg.hot_breakout:g} và giá 24h < +{cfg.hot_breakout_max_chg24:g}%")
    for k, th in (("X", cfg.hot_combo), ("A", cfg.hot_accum), ("C", cfg.hot_rs)):
        if th is not None:
            rule.append(f"{k} ≥ {th:g}")
    return ["## Chính sách HOT đang dùng", "", f"Quy tắc: {' **hoặc** '.join(rule)}; cooldown {cfg.cooldown_h:g}h/coin.",
            "", _md(pd.DataFrame(rows)), "",
            f"EV%/lệnh = win%×{cfg.win_pct:g} − loss%×{cfg.loss_pct:g} (chưa trừ phí ~0.1%/lệnh). "
            "Ngưỡng chọn trên chính dữ liệu này (in-sample): so 2 nửa để thấy độ ổn định, "
            "hiệu quả thật đo bằng tracker khi chạy live.", ""]


def small_tier_section(ps: pd.DataFrame, cfg: Config) -> List[str]:
    """Grid of small-tier HOT rules ((B ≥ b & 24h < cap) or X ≥ x) → pick the best EV at ≤ 3/day."""
    from dataclasses import replace
    d = ps.dropna(subset=["win"])
    bw, bl = d["win"].mean() * 100, d["loss"].mean() * 100
    rows = []
    for b in (None, 85, 90, 95):
        for x in (None, 70, 75, 80, 85):
            if b is None and x is None:
                continue
            c = replace(cfg, small_hot_breakout=b, small_hot_combo=x)
            st = policy_stats(ps, c)
            rows.append({"B≥": b if b is not None else "—", "X≥": x if x is not None else "—",
                         "HOT/ngày": round(st["per_day"], 1), "n": st["n"],
                         "win%": round(st["win"], 1) if st["n"] else None,
                         "loss%": round(st["loss"], 1) if st["n"] else None,
                         "EV%/lệnh": round(st["ev"], 2) if st["n"] else None})
    tt = pd.DataFrame(rows)
    ok = tt[(tt["HOT/ngày"] <= 3) & (tt["n"] >= 20) & (tt["EV%/lệnh"] > 0)].sort_values("EV%/lệnh", ascending=False)
    cur = policy_stats(ps, cfg) if (cfg.small_hot_breakout or cfg.small_hot_combo) else None
    out = ["## Nhóm coin nhỏ (ngoài top, thanh khoản thấp)", "",
           f"{ps['symbol'].nunique()} coin, {len(ps):,} coin-giờ. Nền: win {bw:.1f}%, loss {bl:.1f}%, "
           f"EV {bw * cfg.win_pct / 100 - bl * cfg.loss_pct / 100:+.2f}%. Không có trigger 15m. "
           "RS xếp hạng so với phân phối của nhóm chính.", "",
           "Lưới quy tắc HOT riêng (B kèm giá 24h < +30%):", "", _md(tt), "",
           f"Gợi ý (≤3/ngày, ≥20 mẫu, EV > 0, EV cao nhất): **{ok.iloc[0].to_dict() if len(ok) else 'không có — để digest'}**", ""]
    if cur:
        out.append(f"Đang dùng: B≥{cfg.small_hot_breakout} / X≥{cfg.small_hot_combo} → "
                   f"{cur['per_day']:.1f}/ngày, win {cur['win']:.1f}%, loss {cur['loss']:.1f}%, EV {cur['ev']:+.2f}%")
        out.append("")
    out.append("Coin nhỏ: trượt giá và phí thực tế cao hơn, dễ bị làm giá; số liệu này chưa tính các yếu tố đó.")
    out.append("")
    return out


def _md(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in r.values) + " |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-download instead of using the cache")
    ap.add_argument("--out", default="docs/ALTSCAN_CALIBRATION.md")
    a = ap.parse_args(argv)
    cfg = CFG
    if CACHE.exists() and not a.refresh:
        data = pickle.loads(CACHE.read_bytes())
        print(f"cache {CACHE} ({data['fetched']:%Y-%m-%d %H:%M} UTC)")
    else:
        t0 = time.time()
        client = BinanceFutures()
        data = download(client, cfg)
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_bytes(pickle.dumps(data))
        print(f"downloaded {len(data['raw'])} symbols in {time.time() - t0:.0f}s, {client.requests} requests, "
              f"errors {len(data['errors'])}")

    p_all = build_panel(data, cfg)
    p = p_all[p_all["tier"] == "main"]
    d = p.dropna(subset=["win"])
    base_win = d["win"].mean() * 100
    span = f"{p['open_time'].min():%Y-%m-%d} → {p['open_time'].max():%Y-%m-%d}"
    bins = [0, 20, 30, 40, 50, 60, 70, 80, 90, 101]
    per_day = {"B": 6, "X": 6, "A": 4, "C": 4}
    out = [
        "# Altscan — hiệu chỉnh ngưỡng",
        "",
        f"Dữ liệu (nhóm chính, top {cfg.top_n} ≥ ${cfg.min_quote_vol / 1e6:g}M/24h): {p['symbol'].nunique()} coin, "
        f"{len(p):,} coin-giờ, {span} (UTC). "
        f"Nguồn Binance Futures 1h + OI 1h + funding. Tạo bởi `python -m altscan.calibrate`.",
        "",
        f"**Thắng** = giá chạm +{cfg.win_pct:.0f}% trước khi chạm −{cfg.loss_pct:.0f}% trong {cfg.horizon_h}h, "
        f"vào lệnh ở giá đóng nến 1h. **Nền (mọi coin-giờ): win {base_win:.1f}%**, "
        f"loss {d['loss'].mean() * 100:.1f}%, max_up trung vị {d['max_up'].median():.1f}%.",
        "",
        "Sai lệch cần nhớ: universe = coin đang thanh khoản hôm nay (survivorship), chỉ 1 giai đoạn thị trường "
        "~4 tuần, không tính trượt giá. Nhìn **mức tăng so với nền**, không nhìn win% tuyệt đối.",
        "",
    ]
    suggestions = {}
    for col, label in (("B", "Breakout"), ("X", "Điểm tổng"), ("A", "Gom hàng sớm"), ("C", "Mạnh vs BTC")):
        bt = bucket_table(p, col, bins)
        bt.insert(0, "điểm", [str(i) for i in bt.index])
        ths = list(range(40, 96, 5))
        tt = threshold_table(p, col, ths, cfg)
        sug = suggest(tt, base_win, per_day[col])
        suggestions[col] = sug
        out += [f"## {col} — {label}", "", "Theo dải điểm (mọi coin-giờ):", "", _md(bt.reset_index(drop=True)), "",
                f"Mô phỏng cảnh báo (cooldown {cfg.cooldown_h:.0f}h/coin):", "", _md(tt), "",
                f"Gợi ý ngưỡng: **{sug if sug is not None else 'không đạt tiêu chí'}** "
                f"(≤{per_day[col]} tín hiệu/ngày, win ≥ 1.5× nền, ≥15 mẫu).", ""]
    out += policy_section(p, cfg)
    ps = p_all[p_all["tier"] == "small"]
    if len(ps):
        out += small_tier_section(ps, cfg)
    Path(a.out).write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))
    print("\nSUGGESTED", suggestions)
    p_all.to_pickle(DATA_DIR / "calib_panel.pkl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
