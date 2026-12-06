"""
Phase 2 research on ~6 months of history (altscan.history): out-of-sample check of the live HOT rule,
month by month, plus OI ablation, long/short-ratio features and a short-side scanner.

    PYTHONPATH=. .venv/bin/python -m altscan.research [--out docs/ALTSCAN_RESEARCH.md]

Point-in-time everywhere: tiers = top_n by trailing 24h quote volume at that hour; RS ranked among
that hour's main tier; delisted contracts included; features from closed bars only.
HOT thresholds were calibrated on 2026-11-07 → 12-06, so earlier months are out-of-sample.
"""

from __future__ import annotations

import argparse
import pickle
from dataclasses import replace
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from altscan.backtest import (Costs, ExitRule, PortfolioCfg, bootstrap_ci, plot_equity, run_portfolio,
                              run_trades, simulate_alerts, trade_stats)
from altscan.calibrate import _md
from altscan.config import CFG, DATA_DIR, Config
from altscan.features import RS_WEIGHTS, add_btc_context, hourly_features
from altscan.history import HIST_DIR, klines_between
from altscan.score import hot_kind, ramp, score_frame
from data_loaders.binance_futures import BinanceFutures

IN_SAMPLE_FROM = pd.Timestamp("2026-11-07", tz="UTC")
KEEP = ["close", "chg_1h", "chg_4h", "chg_24h", "chg_72h", "chg_168h", "vol_x", "vol24_ratio", "qv24",
        "brk72", "brk168", "dist_hi72", "close_pos", "range7d", "ema20_4h", "ema50_4h", "rsi_4h", "atr_4h",
        "bbw_pct", "oi_chg_1h", "oi_chg_4h", "oi_chg_24h", "funding", "rs_24h", "rs_72h", "rs_168h",
        "btc_chg_4h", "brk_dn72", "brk_dn168", "dist_lo72",
        "ls_acc", "ls_acc_chg24", "top_pos", "top_acc", "taker4h"]
TP20 = ExitRule("TP20/SL10 72h", sl_pct=10, tp_pct=20, max_hold_h=72)


# --------------------------------------------------------------------------- panel

def load_hist() -> Dict[str, dict]:
    out = {}
    for f in sorted(HIST_DIR.glob("*USDT.pkl")):
        d = pickle.loads(f.read_bytes())
        if len(d["kl"]) >= 400:
            out[d["symbol"]] = d
    return out


def symbol_frame(d: dict, btc: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    kl, met, fu = d["kl"], d["met"], d["fu"]
    oi = met[["ts", "oi"]] if len(met) else None
    f = add_btc_context(hourly_features(kl, oi, fu, now=now), btc)
    k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
    lo72 = k["low"].shift(1).rolling(72, min_periods=48).min()
    lo168 = k["low"].shift(1).rolling(168, min_periods=120).min()
    f["brk_dn72"] = k["close"] < lo72
    f["brk_dn168"] = k["close"] < lo168
    f["dist_lo72"] = (k["close"] / lo72 - 1) * 100
    if len(met):
        m = met.sort_values("ts").copy()
        m["taker4h"] = m["taker"].rolling(4, min_periods=2).mean()
        m["ls_acc_chg24"] = (m["ls_acc"] / m["ls_acc"].shift(24) - 1) * 100
        left = f[["avail"]].reset_index().sort_values("avail")
        j = pd.merge_asof(left, m[["ts", "ls_acc", "ls_acc_chg24", "top_pos", "top_acc", "taker4h"]],
                          left_on="avail", right_on="ts", direction="backward", tolerance=pd.Timedelta(hours=2))
        j = j.set_index("open_time")
        for col in ("ls_acc", "ls_acc_chg24", "top_pos", "top_acc", "taker4h"):
            f[col] = j[col].reindex(f.index)
    else:
        for col in ("ls_acc", "ls_acc_chg24", "top_pos", "top_acc", "taker4h"):
            f[col] = np.nan
    f = f[f["closed"]]
    return f[[c for c in KEEP if c in f.columns]].assign(symbol=d["symbol"])


def pit_rs_rank(p: pd.DataFrame) -> pd.Series:
    """RS rank per hour among that hour's main tier; other coins placed on the main distribution."""
    total = pd.Series(0.0, index=p.index)
    for k, w in RS_WEIGHTS.items():
        piv = p.pivot(index="open_time", columns="symbol", values=k)
        main = p.pivot(index="open_time", columns="symbol", values="is_main").astype(float).fillna(0).astype(bool)
        mvals = piv.where(main)
        rank_main = mvals.rank(axis=1, pct=True)
        out = rank_main.copy()
        arr, marr = piv.to_numpy(float), mvals.to_numpy(float)
        res = out.to_numpy(float)
        for i in range(arr.shape[0]):
            ref = np.sort(marr[i][~np.isnan(marr[i])])
            other = ~main.iloc[i].to_numpy() & ~np.isnan(arr[i])
            if len(ref) and other.any():
                res[i, other] = np.searchsorted(ref, arr[i, other], side="right") / len(ref)
        out = pd.DataFrame(res, index=piv.index, columns=piv.columns).fillna(0.0)
        s = out.stack()
        s.index.names = ["open_time", "symbol"]
        total = total.add(p.join(s.rename("r"), on=["open_time", "symbol"])["r"].fillna(0) * w, fill_value=0)
    return total


def build_panel(hist: Dict[str, dict], cfg: Config) -> pd.DataFrame:
    end = max(d["end"] for d in hist.values())
    start = min(d["start"] for d in hist.values())
    c = BinanceFutures()
    btc_kl = klines_between(c, "BTCUSDT", start - pd.Timedelta(days=30), end)
    btc = hourly_features(btc_kl, now=end)
    frames = [symbol_frame(d, btc, end) for d in hist.values()]
    p = pd.concat(frames).reset_index().rename(columns={"index": "open_time"})
    rk = p.groupby("open_time")["qv24"].rank(ascending=False, method="first")
    p["is_main"] = (rk <= cfg.top_n) & (p["qv24"] >= cfg.min_quote_vol)
    p["tier"] = np.where(p["is_main"], "main", "small")
    p["rs_rank"] = pit_rs_rank(p).to_numpy()
    p = p.dropna(subset=["oi_chg_24h", "bbw_pct", "vol24_ratio", "rsi_4h", "ema50_4h"])
    sc = score_frame(p)
    sc["month"] = sc["open_time"].dt.strftime("%Y-%m")
    return sc.reset_index(drop=True)


def raw_from_hist(hist: Dict[str, dict]) -> Dict[str, tuple]:
    return {s: (d["kl"], None, d["fu"]) for s, d in hist.items()}


# --------------------------------------------------------------------------- events

def events(p: pd.DataFrame, cfg: Config, mask: pd.Series = None, side: int = 1, kind: str = "custom") -> pd.DataFrame:
    q = p[p["tier"] == "main"]
    if mask is None:
        k = hot_kind(q, cfg)
        q = q[(k != "").to_numpy()].assign(kind=k[k != ""].to_numpy())
    else:
        q = q[mask.reindex(q.index).fillna(False).to_numpy()].assign(kind=kind)
    q = q.assign(hit=1.0, side=side)
    ev, _ = simulate_alerts(q, "hit", 1, cfg.cooldown_h)
    return ev.sort_values("open_time").reset_index(drop=True)


def monthly(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for m, g in t.groupby(t["entry_time"].dt.strftime("%Y-%m")):
        st = trade_stats(g)
        rows.append({"tháng": m + (" (in-sample)" if pd.Timestamp(m + "-01", tz="UTC") >= IN_SAMPLE_FROM.floor("D").replace(day=1) else ""),
                     "n": st["n"], "win%": st["win%"], "TB/lệnh%": st["TB/lệnh%"], "PF": st["PF"]})
    return pd.DataFrame(rows)


def score_short(df: pd.DataFrame) -> np.ndarray:
    def col(n):
        return df[n].to_numpy(float) if n in df else np.full(len(df), np.nan)
    level = np.where(col("brk_dn168") > 0, 40, np.where(col("brk_dn72") > 0, 30, 10 * ramp(col("dist_lo72"), 5, 0)))
    s = level + 30 * ramp(col("vol_x"), 1.5, 4.0) + 20 * ramp(col("oi_chg_4h"), 0, 8) \
        + 10 * ramp(1 - col("close_pos"), 0.4, 0.9)
    return np.round(s, 1)


# --------------------------------------------------------------------------- strategy suite

def strategy_masks(p: pd.DataFrame, cfg: Config) -> Dict[str, tuple]:
    """name → (mask over p, side). Main tier only (events() filters); cooldown 6h per coin."""
    hk = hot_kind(p[p["tier"] == "main"], cfg).reindex(p.index).fillna("")
    f = p["funding"]
    m = {
        "HOT live (B≥85 & 24h<30% | X≥70)": (hk != "", 1),
        "B≥85 (breakout có OI)": ((p["B"] >= 85) & (p["chg_24h"] < 30), 1),
        "X≥70 (điểm tổng)": (p["X"] >= 70, 1),
        "A≥65 (gom hàng)": (p["A"] >= 65, 1),
        "C≥90 & RSI4h<75 (mạnh vs BTC)": ((p["C"] >= 90) & (p["rsi_4h"] < 75), 1),
        "Breakout thuần giá (đỉnh 7d, vol×3, không OI)": (p["brk168"].astype(bool) & (p["vol_x"] >= 3) & (p["chg_24h"] < 30), 1),
        "Squeeze: funding ≤ −0.05%, OI24h ≥ +10%, giá 4h > 0": ((f <= -0.0005) & (p["oi_chg_24h"] >= 10) & (p["chg_4h"] > 0), 1),
        "L/S ngược: tài khoản L/S ≤ 0.8 & phá đỉnh 72h, vol×2": ((p["ls_acc"] <= 0.8) & p["brk72"].astype(bool) & (p["vol_x"] >= 2), 1),
        "Top trader long: L/S vị thế top ≥ 2 & X≥50": ((p["top_pos"] >= 2) & (p["X"] >= 50), 1),
        "Taker mua mạnh: taker 4h ≥ 1.3 & phá đỉnh 72h": ((p["taker4h"] >= 1.3) & p["brk72"].astype(bool), 1),
        "HOT + L/S tài khoản ≤ trung vị": ((hk != "") & (p["ls_acc"] <= p["ls_acc"].median()), 1),
        "HOT + funding ≤ 0": ((hk != "") & (f <= 0), 1),
        "Short: S≥90 (phá đáy, vol, OI↑)": ((p["S"] >= 90) & (p["chg_24h"] > -30), -1),
        "Short: S≥90 & RS yếu": ((p["S"] >= 90) & (p["rs_rank"] <= 0.3) & (p["chg_24h"] > -30), -1),
        "Short: funding ≥ 0.05% & giá 24h ≥ +30% (long quá đông)": ((f >= 0.0005) & (p["chg_24h"] >= 30), -1),
        "Short: RSI4h > 85 & 24h ≥ +40% (quá mua)": ((p["rsi_4h"] > 85) & (p["chg_24h"] >= 40), -1),
    }
    # random baseline: same number of entries as HOT, drawn from main-tier coin-hours
    rng = np.random.default_rng(11)
    main_idx = p.index[p["tier"] == "main"]
    n = int((hk != "").sum())
    pick = pd.Series(False, index=p.index)
    pick[rng.choice(main_idx, size=min(n * 3, len(main_idx)), replace=False)] = True
    m["Ngẫu nhiên (đối chứng, long)"] = (pick, 1)
    return m


def strategy_suite(p: pd.DataFrame, cfg: Config, raw: Dict, costs: Costs) -> List[str]:
    exits = [TP20, ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24),
             ExitRule("Trail +15%/10% SL10 72h", sl_pct=10, trail_act=15, trail_pct=10)]
    days = max((p["open_time"].max() - p["open_time"].min()).days, 1)
    rows, best = [], []
    for name, (mask, side) in strategy_masks(p, cfg).items():
        ev = events(p, cfg, mask=mask, side=side, kind=name[:12])
        if ev.empty:
            continue
        for r in exits:
            t = run_trades(ev, raw, r, costs)
            if t.empty:
                continue
            o, i = t[t["entry_time"] < IN_SAMPLE_FROM], t[t["entry_time"] >= IN_SAMPLE_FROM]
            mon = o.groupby(o["entry_time"].dt.strftime("%Y-%m"))["net"].mean()
            st = trade_stats(o)
            row = {"chiến lược": name, "thoát": r.name, "lệnh/ngày": round(len(ev) / days, 1),
                   "n ngoài mẫu": st.get("n", 0), "win%": st.get("win%"), "TB/lệnh ngoài mẫu%": st.get("TB/lệnh%"),
                   "PF": st.get("PF"), "tháng dương": f"{int((mon > 0).sum())}/{len(mon)}",
                   "TB/lệnh in-sample%": round(i["net"].mean() * 100, 2) if len(i) else None}
            rows.append(row)
            if st.get("n", 0) >= 40 and len(mon) >= 4:
                lo, hi = bootstrap_ci(o["net"].to_numpy())
                best.append({**row, "CI90 thấp%": round(lo * 100, 2), "CI90 cao%": round(hi * 100, 2)})
    tab = pd.DataFrame(rows)
    keep = pd.DataFrame(best)
    if len(keep):
        keep = keep[(keep["TB/lệnh ngoài mẫu%"] > 0)].sort_values("TB/lệnh ngoài mẫu%", ascending=False)
    lines = ["## F. Bộ chiến lược (cùng chi phí, cooldown 6h, nhóm chính, cột chính = ngoài mẫu)", "",
             _md(tab), "",
             "Ứng viên (ngoài mẫu ≥40 lệnh, ≥4 tháng, TB/lệnh > 0), kèm khoảng tin cậy 90% bootstrap:", "",
             _md(keep) if len(keep) else "Không chiến lược nào đạt.", "",
             "Một chiến lược chỉ đáng dùng khi CI90 thấp > 0 hoặc đa số tháng dương VÀ tốt hơn hẳn dòng 'Ngẫu nhiên'.", ""]
    pd.to_pickle({"table": tab, "candidates": keep}, DATA_DIR / "strategy_suite.pkl")
    return lines


def regime_section(p: pd.DataFrame, cfg: Config, raw: Dict, costs: Costs) -> List[str]:
    """Alt-market regime per hour (main tier): median 7d return and share above EMA50(4h)."""
    main = p[p["tier"] == "main"]
    reg = pd.DataFrame({"alt7d": main.groupby("open_time")["chg_168h"].median(),
                        "breadth": (main["close"] > main["ema50_4h"]).groupby(main["open_time"]).mean()})
    q = p.join(reg, on="open_time")
    hk = hot_kind(q[q["tier"] == "main"], cfg).reindex(q.index).fillna("")
    TP10 = ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24)
    variants = [("HOT long (live)", hk != "", 1), ("HOT long khi alt 7d > 0", (hk != "") & (q["alt7d"] > 0), 1),
                ("HOT long khi > 60% coin trên EMA50", (hk != "") & (q["breadth"] > 0.6), 1),
                ("Đảo chiều: short HOT (mọi lúc)", hk != "", -1),
                ("Đảo chiều: short HOT khi alt 7d < 0 (bot: R)", (hk != "") & (q["alt7d"] < 0), -1),
                ("Đảo chiều: short HOT khi < 40% coin trên EMA50", (hk != "") & (q["breadth"] < 0.4), -1)]
    rows = []
    for name, mask, side in variants:
        ev = events(q, cfg, mask=mask, side=side, kind="g")
        for r in (TP20, TP10):
            t = run_trades(ev, raw, r, costs)
            o, i = t[t["entry_time"] < IN_SAMPLE_FROM], t[t["entry_time"] >= IN_SAMPLE_FROM]
            mon = o.groupby(o["entry_time"].dt.strftime("%m"))["net"].mean() * 100
            lo, hi = bootstrap_ci(o["net"].to_numpy()) if len(o) > 20 else (np.nan, np.nan)
            rows.append({"chiến lược": name, "thoát": r.name, "n ngoài mẫu": len(o),
                         "TB/lệnh ngoài mẫu%": round(o["net"].mean() * 100, 2), "CI90%": f"{lo * 100:+.2f} → {hi * 100:+.2f}",
                         "theo tháng%": " ".join(f"{m}:{v:+.1f}" for m, v in mon.items()),
                         "07/11→06/12%": round(i["net"].mean() * 100, 2) if len(i) else None})
    monthly_reg = reg.groupby(reg.index.strftime("%Y-%m")).mean().round(2)
    monthly_reg = monthly_reg.reset_index().rename(columns={monthly_reg.index.name or "index": "tháng"})
    return ["## G. Giai đoạn thị trường: theo breakout hay đánh ngược", "",
            "Trạng thái thị trường alt mỗi giờ: trung vị % thay đổi 7 ngày của nhóm chính (alt7d) và tỉ lệ coin trên EMA50 4h.", "",
            _md(monthly_reg), "", _md(pd.DataFrame(rows)), "",
            "Kết luận: breakout HOT long âm ngoài mẫu ở mọi bộ lọc; short đảo chiều khi thị trường alt yếu dương ổn định "
            "nhất (đưa vào bot dạng shadow, kind R). Đã thử ~14 biến thể → vẫn có rủi ro chọn nhờ may; chờ tracker live xác nhận.", ""]


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="docs/ALTSCAN_RESEARCH.md")
    ap.add_argument("--img", default="docs/img/altscan_research_equity.png")
    ap.add_argument("--rebuild", action="store_true", help="rebuild the panel instead of using the cache")
    a = ap.parse_args(argv)
    cfg = CFG
    costs = Costs()
    hist = load_hist()
    cache = DATA_DIR / "research_panel.pkl"
    if cache.exists() and not a.rebuild:
        p = pd.read_pickle(cache)
    else:
        p = build_panel(hist, cfg)
        p.to_pickle(cache)
    raw = raw_from_hist(hist)
    n_delisted = sum(1 for d in hist.values() if d["status"] != "TRADING")
    span = f"{p['open_time'].min():%Y-%m-%d} → {p['open_time'].max():%Y-%m-%d}"
    out = ["# Altscan — nghiên cứu 6 tháng (Phase 2)", "",
           f"{p['symbol'].nunique()} hợp đồng (gồm {n_delisted} đã huỷ niêm yết), {len(p):,} coin-giờ, {span} UTC. "
           "Tier, xếp hạng RS theo thời điểm; chỉ dùng nến đã đóng. Ngưỡng HOT được chọn trên 07/11→06/12 "
           "nên các tháng trước đó là **ngoài mẫu**. Chi phí: phí 0.05%/chiều, trượt 0.05%/chiều, funding thật. "
           "Tạo bởi `python -m altscan.research`.", ""]

    # A. live HOT rule month by month
    ev = events(p, cfg)
    t = run_trades(ev, raw, TP20, costs)
    oos = t[t["entry_time"] < IN_SAMPLE_FROM]
    lo, hi = bootstrap_ci(oos["net"].to_numpy()) if len(oos) > 10 else (np.nan, np.nan)
    st_oos = trade_stats(oos)
    out += ["## A. Quy tắc HOT live, theo tháng (TP20/SL10, giữ ≤72h)", "", _md(monthly(t)), "",
            f"**Ngoài mẫu (trước 07/11): {st_oos}** · khoảng tin cậy 90% TB/lệnh: {lo * 100:+.2f}% → {hi * 100:+.2f}%", ""]

    rules = [TP20, ExitRule("TP30/SL10 72h", sl_pct=10, tp_pct=30), ExitRule("TP15/SL7.5 72h", sl_pct=7.5, tp_pct=15),
             ExitRule("Trail +15%/10% SL10 72h", sl_pct=10, trail_act=15, trail_pct=10),
             ExitRule("Time 24h (SL15)", sl_pct=15, max_hold_h=24), ExitRule("TP20/SL10 24h", sl_pct=10, tp_pct=20, max_hold_h=24)]
    by_rule = {r.name: run_trades(ev, raw, r, costs) for r in rules}
    rr = [{"rule": k, **trade_stats(v[v["entry_time"] < IN_SAMPLE_FROM])} for k, v in by_rule.items()]
    out += ["Các quy tắc thoát lệnh, chỉ phần ngoài mẫu:", "", _md(pd.DataFrame(rr)), ""]

    # portfolio over the whole period
    pr_rows, curves = [], {}
    for risk in (0.005, 0.01):
        pr = run_portfolio(t, PortfolioCfg(risk=risk, max_pos=10))
        if pr.get("trades"):
            pr_rows.append({"rủi ro/lệnh": f"{risk * 100:g}%", "lệnh": pr["trades"], "lãi %": round(pr["ret%"], 1),
                            "maxDD %": round(pr["maxDD%"], 1), "Sharpe": round(pr["sharpe"], 2),
                            "số ngày": round(pr["days"])})
            curves[f"HOT · TP20/SL10 · {risk * 100:g}%/lệnh · ≤10 vị thế"] = pr["equity"]
    plot_equity(curves, Path(a.img))
    out += ["Danh mục cả giai đoạn (≤10 vị thế, ≤1× vốn/vị thế, tổng ≤3×, dừng khi lỗ ngày ≥3%):", "",
            _md(pd.DataFrame(pr_rows)), "", f"![Đường vốn 6 tháng]({Path(a.img).relative_to(Path(a.out).parent).as_posix()})", ""]

    # B. threshold robustness (out-of-sample months only)
    po = p[p["open_time"] < IN_SAMPLE_FROM]
    grid = []
    for b in (80, 85, 90, None):
        for x in (60, 65, 70, 75, None):
            if b is None and x is None:
                continue
            c2 = replace(cfg, hot_breakout=b, hot_combo=x)
            e2 = events(po, c2)
            t2 = run_trades(e2, raw, TP20, costs)
            st = trade_stats(t2)
            days = (po["open_time"].max() - po["open_time"].min()).days or 1
            grid.append({"B≥": b or "—", "X≥": x or "—", "HOT/ngày": round(len(e2) / days, 1), "n": st.get("n", 0),
                         "win%": st.get("win%"), "TB/lệnh%": st.get("TB/lệnh%"), "PF": st.get("PF")})
    out += ["## B. Độ bền ngưỡng (chỉ ngoài mẫu)", "", _md(pd.DataFrame(grid)), ""]

    # C. OI ablation
    p_no = p.copy()
    for col in ("oi_chg_1h", "oi_chg_4h", "oi_chg_24h"):
        p_no[col] = np.nan
    p_no = score_frame(p_no.drop(columns=["A", "B", "C", "X", "tags"]))
    ev_no = events(p_no, cfg)
    t_no = run_trades(ev_no, raw, TP20, costs)
    # matched count: X threshold on the no-OI scores giving ~ the same number of HOT events
    best_x, best_gap = None, 1e9
    for x in range(50, 80):
        n = len(events(p_no, replace(cfg, hot_combo=float(x))))
        if abs(n - len(ev)) < best_gap:
            best_x, best_gap = x, abs(n - len(ev))
    ev_m = events(p_no, replace(cfg, hot_combo=float(best_x)))
    t_m = run_trades(ev_m, raw, TP20, costs)
    abl = [{"điểm": "có OI (live)", **trade_stats(t[t["entry_time"] < IN_SAMPLE_FROM])},
           {"điểm": "bỏ OI, cùng ngưỡng", **trade_stats(t_no[t_no["entry_time"] < IN_SAMPLE_FROM])},
           {"điểm": f"bỏ OI, X≥{best_x} (cùng số tín hiệu)", **trade_stats(t_m[t_m["entry_time"] < IN_SAMPLE_FROM])}]
    out += ["## C. OI đóng góp bao nhiêu (chỉ ngoài mẫu)", "", _md(pd.DataFrame(abl)), ""]

    # D. long/short ratios on HOT trades
    tt = t.merge(ev[["symbol", "open_time", "ls_acc", "ls_acc_chg24", "top_pos", "taker4h", "funding"]]
                 .rename(columns={"funding": "funding_rate"})
                 .assign(entry_time=ev["open_time"] + pd.Timedelta(hours=1)).drop(columns="open_time"),
                 on=["symbol", "entry_time"], how="left")
    rows = []
    for col, label in (("ls_acc", "L/S tài khoản"), ("top_pos", "L/S vị thế top trader"),
                       ("taker4h", "mua/bán chủ động 4h"), ("ls_acc_chg24", "Δ L/S tài khoản 24h %"),
                       ("funding_rate", "funding lúc vào")):
        d = tt.dropna(subset=[col])
        if len(d) < 50:
            continue
        q = pd.qcut(d[col].rank(method="first"), 3, labels=["thấp", "giữa", "cao"])
        for lab, g in d.groupby(q, observed=True):
            st = trade_stats(g)
            o = g[g["entry_time"] < IN_SAMPLE_FROM]
            rows.append({"chỉ số": label, "nhóm": lab, "khoảng": f"{g[col].min():.3g} → {g[col].max():.3g}",
                         "n": st["n"], "win%": st["win%"], "TB/lệnh%": st["TB/lệnh%"],
                         "TB ngoài mẫu%": round(o["net"].mean() * 100, 2) if len(o) else None})
    out += ["## D. Tỉ lệ long/short trên các lệnh HOT (chia 3 nhóm bằng nhau)", "", _md(pd.DataFrame(rows)), "",
            "Đọc: một chỉ số đáng dùng làm bộ lọc khi nhóm tốt hơn hẳn và vẫn đúng ở phần ngoài mẫu.", ""]

    # E. short side
    p["S"] = score_short(p)
    srows = []
    for th in (85, 90, 95):
        for name, ctx in (("không lọc", pd.Series(True, index=p.index)),
                          ("RS yếu (≤0.3)", p["rs_rank"] <= 0.3),
                          ("funding > 0.01%", p["funding"] > 0.0001),
                          ("RS yếu & BTC 4h < 0", (p["rs_rank"] <= 0.3) & (p["btc_chg_4h"] < 0))):
            m = (p["S"] >= th) & ctx & (p["chg_24h"].fillna(0) > -30)
            es = events(p, cfg, mask=m, side=-1, kind="S")
            for r in (ExitRule("TP20/SL10 72h", sl_pct=10, tp_pct=20), ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24)):
                ts = run_trades(es, raw, r, costs)
                o = ts[ts["entry_time"] < IN_SAMPLE_FROM] if len(ts) else ts
                st = trade_stats(ts)
                srows.append({"S≥": th, "bối cảnh": name, "thoát": r.name, "n": st.get("n", 0), "win%": st.get("win%"),
                              "TB/lệnh%": st.get("TB/lệnh%"), "TB ngoài mẫu%": round(o["net"].mean() * 100, 2) if len(o) else None})
    out += ["## E. Phía short (phá đáy + volume + OI tăng + nến đóng gần đáy)", "", _md(pd.DataFrame(srows)), ""]

    # F. strategy suite: every idea we can test on this data, same costs, cooldown, months
    out += strategy_suite(p, cfg, raw, costs)
    # G. market regime: HOT long vs fading HOT (short) by alt-market state
    out += regime_section(p, cfg, raw, costs)

    out += ["## Giới hạn", "",
            "- 6 tháng, một vài giai đoạn thị trường; altcoin giảm/tăng theo BTC nên các tháng không độc lập hoàn toàn.",
            "- Vào lệnh ở giá đóng nến 1h tín hiệu; live báo trên nến đang chạy (có thể sớm hơn hoặc trễ hơn).",
            "- OI/long-short từ file metrics 5 phút của Binance Vision, lấy giá trị cuối mỗi giờ.", ""]
    Path(a.out).write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))
    pd.to_pickle({"trades": t, "events": ev}, DATA_DIR / "research_result.pkl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
