"""
Screener-style filters on top of altscan HOT signals (Coinglass-like: OI/market cap, OI $, 24h volume $,
account and top-trader long/short ratios, 1h/24h price / volume / OI change), backtested on ~6 months.

    PYTHONPATH=. .venv/bin/python -m altscan.filter_study [--out docs/ALTSCAN_FILTERS.md] [--refresh-cg]

Inputs: data/altscan/research_panel.pkl + data/altscan/hist/*.pkl (python -m altscan.research builds them).
Each variant = live HOT rule AND a gate, gate applied *before* the 6h cooldown (as live would).
Trades: long at the signal bar close, TP20/SL10 ≤72h (same as the live tracker), fee+slippage+funding.

Market cap history: CoinGecko's circulating supply *today* × the Binance price at each hour
(free API has no 6-month supply history). Token unlocks make old OI/mcap a bit too high; coins with no
CoinGecko match (mostly delisted or brand-new) fail any OI/mcap gate.
"""

from __future__ import annotations

import argparse
import json
import pickle
from typing import Callable, Dict, List, Tuple

import numpy as np
import pandas as pd

from altscan.backtest import Costs, ExitRule, bootstrap_ci, simulate_trade
from altscan.calibrate import _md, simulate_alerts
from altscan.config import CFG, DATA_DIR, ROOT
from altscan.history import HIST_DIR
from altscan.score import hot_kind
from data_loaders.coingecko import fetch_markets, match_binance

SPLIT = pd.Timestamp("2026-11-07", tz="UTC")     # HOT thresholds were tuned after this → earlier = out-of-sample
RULE = ExitRule("TP20/SL10 72h", sl_pct=10, tp_pct=20, max_hold_h=72)
CG_CACHE = DATA_DIR / "cg_markets.json"


# --------------------------------------------------------------------------- data

def load_inputs(refresh_cg: bool = False) -> Tuple[pd.DataFrame, Dict[str, dict], list]:
    p = pd.read_pickle(DATA_DIR / "research_panel.pkl")
    p = p[p["tier"] == "main"].copy()
    hist = {}
    for f in sorted(HIST_DIR.glob("*USDT.pkl")):
        d = pickle.loads(f.read_bytes())
        if d["symbol"] in set(p["symbol"].unique()):
            hist[d["symbol"]] = d
    if refresh_cg or not CG_CACHE.exists():
        CG_CACHE.write_text(json.dumps(fetch_markets(pages=8)))
    markets = json.loads(CG_CACHE.read_text())
    return p, hist, markets


def add_screener_cols(p: pd.DataFrame, hist: Dict[str, dict], markets: list) -> pd.DataFrame:
    """oi_usd, mcap, oi_mcap, qv_chg24, top_div on the panel (point-in-time except supply)."""
    parts = []
    for sym, g in p.groupby("symbol", sort=False):
        g = g.sort_values("open_time")
        met = hist.get(sym, {}).get("met")
        if met is not None and len(met):
            m = met[["ts", "oi"]].sort_values("ts")
            j = pd.merge_asof(g[["open_time"]].assign(t=g["open_time"] + pd.Timedelta(hours=1)), m,
                              left_on="t", right_on="ts", direction="backward", tolerance=pd.Timedelta(hours=2))
            oi = j["oi"].to_numpy(float)
        else:
            oi = np.full(len(g), np.nan)
        g = g.assign(oi_usd=oi * g["close"].to_numpy(float))
        prev = g.set_index("open_time")["qv24"].reindex(g["open_time"] - pd.Timedelta(hours=24)).to_numpy(float)
        g["qv_chg24"] = (g["qv24"].to_numpy(float) / prev - 1) * 100
        parts.append(g)
    p = pd.concat(parts)
    last_px = p.sort_values("open_time").groupby("symbol")["close"].last().to_dict()
    cm = match_binance(markets, last_px)
    supply = p["symbol"].map({s: m.circ_supply for s, m in cm.items()})
    mult = p["symbol"].map({s: m.mult for s, m in cm.items()})
    p["mcap"] = supply * p["close"] / mult
    p["oi_mcap"] = p["oi_usd"] / p["mcap"]
    p["top_div"] = p["top_pos"] / p["ls_acc"]
    p.attrs["cg_matched"] = len(cm)
    return p


# --------------------------------------------------------------------------- trades

class Trader:
    """Simulates each candidate (symbol, open_time) once, memoised."""

    def __init__(self, hist: Dict[str, dict], costs: Costs = Costs(), rule: ExitRule = RULE, side: int = 1):
        self.k = {s: d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
                  for s, d in hist.items()}
        self.fu = {s: d["fu"] for s, d in hist.items()}
        self.costs, self.rule, self.side, self.memo = costs, rule, side, {}

    def with_rule(self, rule: ExitRule, side: int = 1) -> "Trader":
        t = Trader.__new__(Trader)
        t.k, t.fu, t.costs, t.rule, t.side, t.memo = self.k, self.fu, self.costs, rule, side, {}
        return t

    def trade(self, sym: str, t: pd.Timestamp, close: float, atr: float = 0.0):
        key = (sym, t)
        if key not in self.memo:
            k = self.k[sym]
            after = k[k.index >= t + pd.Timedelta(hours=1)]
            if len(after) < self.rule.max_hold_h + 1:
                self.memo[key] = None
            else:
                r = simulate_trade(close, atr, after, self.fu[sym], self.rule, self.costs, self.costs.slip_main,
                                   side=self.side)
                self.memo[key] = (r["net"], r["reason"] == "target", r["sl_dist"])
        return self.memo[key]

    def run(self, ev: pd.DataFrame) -> pd.DataFrame:
        rows = []
        atr = ev["atr_4h"].fillna(0).to_numpy(float) if "atr_4h" in ev else np.zeros(len(ev))
        for s, t, c, a in zip(ev["symbol"], ev["open_time"], ev["close"], atr):
            r = self.trade(s, t, c, a)
            if r is not None:
                rows.append((s, t, r[0], r[1], r[2]))
        return pd.DataFrame(rows, columns=["symbol", "t", "net", "tp", "sl_dist"])


def stats(t: pd.DataFrame, days: float) -> dict:
    if len(t) < 1:
        return {"n": 0}
    oos, ins = t[t["t"] < SPLIT], t[t["t"] >= SPLIT]
    months = t.groupby(t["t"].dt.strftime("%Y-%m"))["net"].mean()
    lo, hi = bootstrap_ci(t["net"].to_numpy(), n=2000) if len(t) >= 20 else (np.nan, np.nan)
    wins, losses = t.loc[t["net"] > 0, "net"].sum(), -t.loc[t["net"] <= 0, "net"].sum()
    return {"n": len(t), "/ngày": round(len(t) / days, 1),
            "chạm TP%": round(t["tp"].mean() * 100, 1),
            "lãi%": round((t["net"] > 0).mean() * 100, 1),
            "TB/lệnh%": round(t["net"].mean() * 100, 2),
            "CI90%": f"{lo * 100:+.2f}…{hi * 100:+.2f}" if np.isfinite(lo) else "",
            "PF": round(wins / losses, 2) if losses > 0 else None,
            "ngoài mẫu%": round(oos["net"].mean() * 100, 2) if len(oos) else None,
            "trong mẫu%": round(ins["net"].mean() * 100, 2) if len(ins) else None,
            "tháng>0": f"{int((months > 0).sum())}/{len(months)}"}


# --------------------------------------------------------------------------- variants

Gate = Callable[[pd.DataFrame], pd.Series]


def gates() -> Dict[str, Dict[str, Gate]]:
    g: Dict[str, Dict[str, Gate]] = {}
    g["Thanh khoản"] = {
        "Vol 24h ≥ $10M": lambda p: p["qv24"] >= 10e6,
        "Vol 24h ≥ $20M": lambda p: p["qv24"] >= 20e6,
        "Vol 24h ≥ $50M": lambda p: p["qv24"] >= 50e6,
        "OI ≥ $2M": lambda p: p["oi_usd"] >= 2e6,
        "OI ≥ $5M": lambda p: p["oi_usd"] >= 5e6,
        "OI ≥ $10M": lambda p: p["oi_usd"] >= 10e6,
    }
    g["OI / vốn hoá"] = {
        "OI/mcap ≥ 0.6": lambda p: p["oi_mcap"] >= 0.6,
        "OI/mcap ≥ 0.3": lambda p: p["oi_mcap"] >= 0.3,
        "OI/mcap ≥ 0.2": lambda p: p["oi_mcap"] >= 0.2,
        "OI/mcap ≥ 0.1": lambda p: p["oi_mcap"] >= 0.1,
        "OI/mcap ≥ 0.05": lambda p: p["oi_mcap"] >= 0.05,
        "OI/mcap < 0.1": lambda p: p["oi_mcap"] < 0.1,
        "OI/mcap < 0.3": lambda p: p["oi_mcap"] < 0.3,
    }
    g["Long/short"] = {
        "L/S tài khoản ≤ 1": lambda p: p["ls_acc"] <= 1.0,
        "L/S tài khoản ≤ 1.5": lambda p: p["ls_acc"] <= 1.5,
        "L/S tài khoản ≥ 2": lambda p: p["ls_acc"] >= 2.0,
        "L/S tài khoản giảm 24h": lambda p: p["ls_acc_chg24"] < 0,
        "Top trader TK ≤ 1": lambda p: p["top_acc"] <= 1.0,
        "Top trader TK ≥ 1.5": lambda p: p["top_acc"] >= 1.5,
        "Top trader vị thế ≥ 1.5": lambda p: p["top_pos"] >= 1.5,
        "Top vị thế / L/S TK ≥ 1 (cá mập long hơn đám đông)": lambda p: p["top_div"] >= 1.0,
        "Top vị thế / L/S TK ≥ 1.3": lambda p: p["top_div"] >= 1.3,
    }
    g["Biến động 1h / 24h"] = {
        "Giá 1h > 0": lambda p: p["chg_1h"] > 0,
        "Giá 1h > +2%": lambda p: p["chg_1h"] > 2,
        "Giá 24h 0…15%": lambda p: (p["chg_24h"] > 0) & (p["chg_24h"] < 15),
        "Giá 24h < 10%": lambda p: p["chg_24h"] < 10,
        "Vol 1h ≥ 2× TB 24h": lambda p: p["vol_x"] >= 2,
        "Vol 24h tăng ≥ 50% so hôm qua": lambda p: p["qv_chg24"] >= 50,
        "Vol 24h tăng ≥ 0%": lambda p: p["qv_chg24"] >= 0,
        "OI 1h > 0": lambda p: p["oi_chg_1h"] > 0,
        "OI 24h > 0": lambda p: p["oi_chg_24h"] > 0,
        "OI 24h ≥ +10%": lambda p: p["oi_chg_24h"] >= 10,
        "OI 24h ≥ +25%": lambda p: p["oi_chg_24h"] >= 25,
    }
    scr = lambda p: (p["oi_mcap"] >= 0.6) & (p["oi_usd"] >= 5e6) & (p["qv24"] >= 50e6)
    g["Tổ hợp"] = {
        "Screener gốc: OI/mcap≥0.6 & OI≥$5M & Vol≥$50M": scr,
        "Nới: OI≥$5M & Vol≥$50M": lambda p: (p["oi_usd"] >= 5e6) & (p["qv24"] >= 50e6),
        "Nới: OI/mcap≥0.2 & OI≥$5M & Vol≥$20M": lambda p: (p["oi_mcap"] >= 0.2) & (p["oi_usd"] >= 5e6) & (p["qv24"] >= 20e6),
        "Nới: OI/mcap≥0.1 & OI≥$5M & Vol≥$20M": lambda p: (p["oi_mcap"] >= 0.1) & (p["oi_usd"] >= 5e6) & (p["qv24"] >= 20e6),
    }
    return g


def hot_events(p: pd.DataFrame, gate: pd.Series = None) -> pd.DataFrame:
    q = p if gate is None else p[gate.fillna(False).to_numpy()]
    ev, _ = simulate_alerts(q.assign(hit=1.0), "hit", 1, CFG.cooldown_h)
    return ev


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="docs/ALTSCAN_FILTERS.md")
    ap.add_argument("--refresh-cg", action="store_true")
    ap.add_argument("--extra", default="", help="python file defining EXTRA = {name: gate} to test as well")
    a = ap.parse_args(argv)

    p, hist, markets = load_inputs(a.refresh_cg)
    p = add_screener_cols(p, hist, markets)
    days = (p["open_time"].max() - p["open_time"].min()).total_seconds() / 86400
    hk = hot_kind(p, CFG)
    hot = p[(hk != "").to_numpy()].copy()
    tr = Trader(hist)

    # how many coins pass each liquidity gate (median coin count per hour, main tier)
    surv = []
    for name, gfn in {**gates()["Thanh khoản"], **gates()["OI / vốn hoá"], **gates()["Tổ hợp"]}.items():
        per_h = gfn(p).fillna(False).groupby(p["open_time"]).sum()
        surv.append({"bộ lọc": name, "coin qua lọc / giờ (trung vị)": int(per_h.median()),
                     "min": int(per_h.min()), "max": int(per_h.max())})
    coins_h = int(p.groupby("open_time").size().median())

    base = stats(tr.run(hot_events(hot)), days)
    sections = []
    groups = gates()
    if a.extra:
        ns: dict = {}
        exec(open(a.extra).read(), ns)
        groups["Thêm"] = ns["EXTRA"]
    for grp, gs in groups.items():
        rows = [{"bộ lọc": "HOT hiện tại (không lọc thêm)", **base}]
        for name, gfn in gs.items():
            rows.append({"bộ lọc": name, **stats(tr.run(hot_events(hot, gfn(hot))), days)})
        sections.append((grp, pd.DataFrame(rows)))

    # long gate chosen for live + exit rules
    exits_long = [RULE, ExitRule("TP15/SL7.5 72h", sl_pct=7.5, tp_pct=15), ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24),
                  ExitRule("TP30/SL10 72h", sl_pct=10, tp_pct=30), ExitRule("ATR SL2/TP4 72h", sl_atr=2, tp_atr=4),
                  ExitRule("ATR SL1.5/TP3 72h", sl_atr=1.5, tp_atr=3)]
    live_gate = (hot["oi_mcap"] >= CFG.long_oi_mcap_min) | (hot["top_acc"] <= CFG.long_top_acc_max)
    rows = []
    for gname, g in (("HOT hiện tại", None), ("HOT + (OI/mcap≥0.2 hoặc top trader TK≤1)", live_gate)):
        ev = hot_events(hot, g)
        for r in exits_long:
            rows.append({"long": gname, "TP/SL": r.name, **stats(tr.with_rule(r, 1).run(ev), days)})
    sections.append(("Long: bộ lọc chọn + các kiểu TP/SL", pd.DataFrame(rows)))

    # short side: "R" fade (HOT while the alt market is weak) and its gates
    alt7d = p.groupby("open_time")["chg_168h"].median()
    hot["alt7d"] = hot["open_time"].map(alt7d)
    weak = hot["alt7d"] < CFG.fade_alt7d_max
    exits_short = [ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24),
                   ExitRule("TP12/SL6 48h", sl_pct=6, tp_pct=12, max_hold_h=48),
                   ExitRule("TP15/SL7.5 48h", sl_pct=7.5, tp_pct=15, max_hold_h=48),
                   ExitRule("ATR SL2/TP4 48h", sl_atr=2, tp_atr=4, max_hold_h=48)]
    sg = {"R cũ: HOT & alt 7d < 0": weak,
          "R & L/S tài khoản ≥ 1.5": weak & (hot["ls_acc"] >= 1.5),
          "R & L/S tài khoản ≥ 2": weak & (hot["ls_acc"] >= 2),
          "R & L/S tài khoản ≥ 2.5": weak & (hot["ls_acc"] >= 2.5),
          "R & L/S ≥ 2 & OI ≥ $2M (live)": weak & (hot["ls_acc"] >= 2) & (hot["oi_usd"] >= 2e6),
          "R & OI/mcap ≥ 0.2": weak & (hot["oi_mcap"] >= 0.2),
          "Short mọi HOT (không lọc thị trường)": None}
    rows = []
    for gname, g in sg.items():
        ev = hot_events(hot, g)
        for r in exits_short:
            rows.append({"short": gname, "TP/SL": r.name, **stats(tr.with_rule(r, -1).run(ev), days)})
    sections.append(("Short: chiến lược R (coin HOT khi alt yếu) + bộ lọc L/S", pd.DataFrame(rows)))

    span = f"{p['open_time'].min():%d/%m/%Y} → {p['open_time'].max():%d/%m/%Y}"
    out = ["# Altscan: bộ lọc kiểu screener (OI/vốn hoá, OI $, vol $, L/S, biến động 1h/24h)", "",
           f"{p['symbol'].nunique()} coin tier chính, {span} ({days:.0f} ngày), trung vị {coins_h} coin/giờ. "
           f"Vốn hoá CoinGecko khớp {p.attrs['cg_matched']} coin. Lệnh: long tại giá đóng nến tín hiệu, TP +20% / SL −10% / tối đa 72h, "
           "phí + trượt + funding thật. HOT = quy tắc live (B≥85 & 24h<30% hoặc X≥70), bộ lọc áp trước cooldown 6h. "
           f"Ngoài mẫu = trước {SPLIT:%d/%m} (ngưỡng HOT chọn sau ngày đó). Tạo bởi `python -m altscan.filter_study`.", "",
           "## Kết luận", "",
           "- **Screener gốc (OI/mcap ≥ 0.6 & OI ≥ $5M & vol 24h ≥ $50M) quá chặt**: trung vị 1 coin/giờ qua lọc, "
           "HOT kèm lọc này chỉ ra 8 lệnh trong 6 tháng (−6%/lệnh). OI/mcap ≥ 0.6 riêng: ~5 coin/giờ.",
           "- **Lọc thanh khoản không cứu được long**: vol ≥ $50M còn tệ hơn (coin to ít khi chạy +20%). OI ≥ $5M, vol ≥ $10M "
           "chỉ bớt lỗ.",
           "- **Long**: HOT hiện tại ≈ −0.9%/lệnh (CI90 âm). Tốt nhất là giữ HOT khi OI/mcap ≥ 0.2 *hoặc* top trader TK ≤ 1: "
           "+0.56%/lệnh, 5/7 tháng dương, nhưng CI90 vẫn chứa 0 và đổi ngưỡng 0.15/0.25 là về ~0 → lợi thế yếu, mong manh.",
           "- **Short R + L/S tài khoản ≥ 2 là phát hiện chắc nhất**: lợi nhuận tăng đều theo ngưỡng L/S (1.5 → 2 → 2.5), "
           "dương cả ngoài mẫu lẫn trong mẫu, 7/7 tháng, vẫn dương khi vào lệnh trễ 1h. Live dùng L/S ≥ 2 & OI ≥ $2M, "
           "TP 4 ATR / SL 2 ATR (4h) / 48h.",
           "- Biến động 1h/24h (giá, vol, OI) gần như trùng với điều kiện HOT sẵn có nên không thêm gì.",
           "- Hạn chế: vốn hoá dựng từ cung lưu hành *hôm nay*; chỉ 6 tháng, chủ yếu thị trường alt yếu; nhiều biến thể "
           "được thử trên cùng dữ liệu nên con số thật có thể thấp hơn. Theo dõi live trước khi tăng vốn.", "",
           "## Số coin còn lại sau mỗi bộ lọc thanh khoản", "", _md(pd.DataFrame(surv)), ""]
    for grp, df in sections:
        out += [f"## {grp}", "", _md(df), ""]
    path = ROOT / a.out
    path.write_text("\n".join(out))
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
