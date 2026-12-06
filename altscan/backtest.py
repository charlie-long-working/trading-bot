"""
Trade-level backtest of altscan HOT signals: real exits, costs and a portfolio.

    PYTHONPATH=. .venv/bin/python -m altscan.backtest [--out docs/ALTSCAN_BACKTEST.md]

Inputs: the caches written by `python -m altscan.calibrate` (data/altscan/calib_raw.pkl = 1h klines,
OI, funding; calib_panel.pkl = scored coin-hours). Run calibrate --refresh first for fresh data.

Per trade (long only, like the live bot):
  entry  = close of the signal's 1h bar (live alerts fire on the forming bar, so this is a little late);
           `--delay 1` enters one bar later to test latency.
  exits  = an ExitRule: fixed % TP/SL, ATR-based TP/SL, trailing stop, max holding time.
           Within a bar the stop is checked before the target (conservative); gaps fill at the open.
  costs  = taker fee each side + slippage (higher for the small tier) + funding paid/received
           at each 8h funding stamp while the position is open.
Portfolio: fixed-fractional risk per trade (notional = equity × risk / stop distance), max open
positions, gross-exposure cap, daily loss limit (no new entries for the rest of the VN day),
hourly mark-to-market equity → drawdown, Sharpe, Sortino.
Robustness: 2-fold walk-forward (pick the exit rule on one half, score it on the other) and a
bootstrap CI of the mean trade.

Limits: ~30 days of OI history (Binance keeps 30 days) → few hundred trades, one market regime,
universe = coins liquid today. Treat numbers as a sanity check, not a forecast.
"""

from __future__ import annotations

import argparse
import math
import pickle
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from altscan import calibrate as c1
from altscan.calibrate import _md, simulate_alerts
from altscan.config import CFG, DATA_DIR, Config
from altscan.score import hot_kind

VN = "Asia/Ho_Chi_Minh"


# --------------------------------------------------------------------------- rules & costs

@dataclass(frozen=True)
class ExitRule:
    name: str
    sl_pct: Optional[float] = None      # stop % below entry
    tp_pct: Optional[float] = None      # target % above entry
    sl_atr: Optional[float] = None      # stop = k × ATR(4h)
    tp_atr: Optional[float] = None      # target = m × ATR(4h)
    trail_act: Optional[float] = None   # % gain (on the high) that arms the trailing stop
    trail_pct: Optional[float] = None   # trailing distance below the peak, %
    max_hold_h: int = 72


@dataclass(frozen=True)
class Costs:
    fee: float = 0.0005                 # taker, per side (Binance/OKX VIP0 ≈ 0.05%)
    slip_main: float = 0.0005           # per side
    slip_small: float = 0.0020
    funding: bool = True


@dataclass(frozen=True)
class PortfolioCfg:
    risk: float = 0.01                  # equity fraction lost if the stop is hit
    max_pos: int = 5
    max_pos_notional: float = 1.0       # × equity per position (≈ leverage cap per trade)
    max_gross: float = 3.0              # × equity across positions
    daily_loss: float = 0.03            # stop new entries for the VN day after this realized loss
    no_stop_notional: float = 0.2       # × equity for rules without a stop


def rule_grid() -> List[ExitRule]:
    rules = []
    for tp, sl in ((8, 4), (10, 5), (12, 6), (15, 7.5), (20, 10), (30, 10), (20, 6)):
        for h in (24, 72):
            rules.append(ExitRule(f"TP{tp:g}/SL{sl:g} {h}h", sl_pct=sl, tp_pct=tp, max_hold_h=h))
    for k, m in ((1.5, 3), (1.5, 5), (2.5, 5), (2.5, 8)):
        rules.append(ExitRule(f"ATR SL{k:g}/TP{m:g} 72h", sl_atr=k, tp_atr=m, max_hold_h=72))
    for act, tr, sl in ((5, 5, 6), (8, 6, 8), (10, 8, 10), (15, 10, 10)):
        rules.append(ExitRule(f"Trail +{act:g}%/{tr:g}% SL{sl:g} 72h", sl_pct=sl, trail_act=act, trail_pct=tr))
    for h in (12, 24, 48, 72):
        rules.append(ExitRule(f"Time {h}h (SL15)", sl_pct=15, max_hold_h=h))
    return rules


# --------------------------------------------------------------------------- single trade

def simulate_trade(entry_px: float, atr: float, bars: pd.DataFrame, fund: Optional[pd.DataFrame],
                   rule: ExitRule, costs: Costs, slip: float, side: int = 1) -> dict:
    """bars: 1h bars after entry (index open_time; open/high/low/close), oldest first.
    side = 1 long, -1 short (stop above entry, target below, short receives positive funding)."""
    b = bars.head(rule.max_hold_h)
    o, hi, lo, cl = (b[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    # distances as fractions of entry; levels mirror for shorts
    sl_d = []
    if rule.sl_pct is not None:
        sl_d.append(rule.sl_pct / 100)
    if rule.sl_atr is not None and atr and atr > 0:
        sl_d.append(rule.sl_atr * atr / entry_px)
    tp_d = []
    if rule.tp_pct is not None:
        tp_d.append(rule.tp_pct / 100)
    if rule.tp_atr is not None and atr and atr > 0:
        tp_d.append(rule.tp_atr * atr / entry_px)
    sl_dist = min(sl_d) if sl_d else None
    stop = entry_px * (1 - side * sl_dist) if sl_dist is not None else (-math.inf if side > 0 else math.inf)
    tp = entry_px * (1 + side * min(tp_d)) if tp_d else (math.inf if side > 0 else -math.inf)
    init_stop = stop
    best = entry_px                                        # peak (long) / trough (short)
    adverse = lo if side > 0 else hi                       # extreme that hits the stop
    favour = hi if side > 0 else lo                        # extreme that hits the target

    def beyond(x, level, toward):                          # x crossed `level` in direction `toward`
        return x <= level if toward < 0 else x >= level

    exit_px, reason, i_exit = None, "time", len(b) - 1
    for i in range(len(b)):
        if beyond(o[i], stop, -side):
            exit_px, reason, i_exit = o[i], "stop", i
            break
        if beyond(adverse[i], stop, -side):
            exit_px, reason, i_exit = stop, "stop", i
            break
        if beyond(o[i], tp, side):
            exit_px, reason, i_exit = o[i], "target", i
            break
        if beyond(favour[i], tp, side):
            exit_px, reason, i_exit = tp, "target", i
            break
        best = max(best, favour[i]) if side > 0 else min(best, favour[i])
        if rule.trail_pct is not None and side * (best / entry_px - 1) >= (rule.trail_act or 0) / 100:
            trail = best * (1 - side * rule.trail_pct / 100)
            stop = max(stop, trail) if side > 0 else min(stop, trail)   # applies from the next bar
    if exit_px is None:
        exit_px = cl[-1]
    if reason == "stop" and stop != init_stop:
        reason = "trail"
    entry_t = b.index[0]
    exit_t = b.index[i_exit] + pd.Timedelta(hours=1)
    if side > 0:
        gross = (exit_px * (1 - slip)) / (entry_px * (1 + slip)) - 1
    else:
        gross = 1 - (exit_px * (1 + slip)) / (entry_px * (1 - slip))
    fcost = 0.0
    if costs.funding and fund is not None and len(fund):
        m = (fund["ts"] > entry_t) & (fund["ts"] <= exit_t)
        fcost = side * float(fund.loc[m, "funding"].sum())      # longs pay positive funding, shorts receive it
    net = gross - 2 * costs.fee - fcost
    seg_hi = hi[: i_exit + 1].max()
    seg_lo = lo[: i_exit + 1].min()
    mfe = (seg_hi / entry_px - 1) if side > 0 else (1 - seg_lo / entry_px)
    mae = (seg_lo / entry_px - 1) if side > 0 else (1 - seg_hi / entry_px)
    return {"exit_time": exit_t, "exit_px": exit_px, "reason": reason, "hold_h": i_exit + 1,
            "gross": gross, "funding": fcost, "net": net, "sl_dist": sl_dist,
            "mfe": mfe, "mae": mae}


# --------------------------------------------------------------------------- events

def point_in_time_tiers(panel: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Re-tier every coin-hour by the trailing 24h quote volume *at that hour* (top_n, ≥ min_quote_vol),
    as the live bot does, instead of today's ranking (which favours coins that just pumped)."""
    p = panel.copy()
    rk = p.groupby("open_time")["qv24"].rank(ascending=False, method="first")
    p["tier"] = np.where((rk <= cfg.top_n) & (p["qv24"] >= cfg.min_quote_vol), "main", "small")
    return p


def build_events(panel: pd.DataFrame, cfg: Config, tier: str = "main",
                 mask: Optional[pd.Series] = None) -> pd.DataFrame:
    """HOT events (live rule unless `mask` given) with the live cooldown per coin."""
    p = panel[panel["tier"] == tier].copy()
    if mask is None:
        k = hot_kind(p, cfg)
        p = p[(k != "").to_numpy()].assign(kind=k[k != ""].to_numpy())
    else:
        p = p[mask.reindex(p.index).fillna(False).to_numpy()].assign(kind="custom")
    p["hit"] = 1.0
    ev, _ = simulate_alerts(p, "hit", 1, cfg.cooldown_h)
    return ev.sort_values("open_time").reset_index(drop=True)


def run_trades(events: pd.DataFrame, raw: Dict, rule: ExitRule, costs: Costs, delay: int = 0) -> pd.DataFrame:
    rows = []
    for _, e in events.iterrows():
        kl, _oi, fu = raw[e["symbol"]]
        k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
        sig_close_t = e["open_time"] + pd.Timedelta(hours=1)
        after = k[k.index >= sig_close_t + pd.Timedelta(hours=delay)]
        if len(after) < rule.max_hold_h + 1:
            continue                                         # incomplete window at the end of data
        if delay:
            entry_px = float(k.loc[k.index < sig_close_t + pd.Timedelta(hours=delay), "close"].iloc[-1])
        else:
            entry_px = float(e["close"])
        slip = costs.slip_small if e.get("tier") == "small" else costs.slip_main
        side = int(e.get("side", 1) or 1)
        res = simulate_trade(entry_px, float(e.get("atr_4h") or 0), after, fu, rule, costs, slip, side=side)
        rows.append({"symbol": e["symbol"], "kind": e["kind"], "tier": e.get("tier", "main"), "side": side,
                     "entry_time": after.index[0], "entry_px": entry_px, "X": e["X"], "B": e["B"],
                     "path": after["close"].head(rule.max_hold_h).to_numpy(float), **res})
    return pd.DataFrame(rows)


def trade_stats(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"n": 0}
    wins, losses = t.loc[t["net"] > 0, "net"], t.loc[t["net"] <= 0, "net"]
    pf = wins.sum() / -losses.sum() if losses.sum() < 0 else float("inf")
    return {"n": len(t), "win%": round(len(wins) / len(t) * 100, 1),
            "TB/lệnh%": round(t["net"].mean() * 100, 2), "trung vị%": round(t["net"].median() * 100, 2),
            "lãi TB%": round(wins.mean() * 100, 2) if len(wins) else 0.0,
            "lỗ TB%": round(losses.mean() * 100, 2) if len(losses) else 0.0,
            "PF": round(pf, 2) if np.isfinite(pf) else "∞", "giữ TB h": round(t["hold_h"].mean(), 1),
            "phí+trượt%": round((t["gross"] - t["net"] - t["funding"]).mean() * 100, 2),
            "funding%": round(-t["funding"].mean() * 100, 2)}


# --------------------------------------------------------------------------- portfolio

def run_portfolio(trades: pd.DataFrame, pc: PortfolioCfg, start: float = 1.0) -> dict:
    t = trades.sort_values("entry_time").reset_index(drop=True)
    cash = start
    open_pos: List[dict] = []
    taken, skipped = [], {"full": 0, "gross": 0, "daily": 0}
    day_pnl: Dict[str, float] = {}
    day_start: Dict[str, float] = {}
    for _, r in t.iterrows():
        now = r["entry_time"]
        for pos in [p for p in open_pos if p["exit_time"] <= now]:
            pnl = pos["notional"] * pos["net"]
            cash += pnl
            d = pos["exit_time"].tz_convert(VN).strftime("%Y-%m-%d")
            day_pnl[d] = day_pnl.get(d, 0.0) + pnl
            open_pos.remove(pos)
        day = now.tz_convert(VN).strftime("%Y-%m-%d")
        day_start.setdefault(day, cash)
        if day_pnl.get(day, 0.0) <= -pc.daily_loss * day_start[day]:
            skipped["daily"] += 1
            continue
        if len(open_pos) >= pc.max_pos:
            skipped["full"] += 1
            continue
        sl = r["sl_dist"]
        notional = cash * (pc.risk / sl if sl and sl > 0 else pc.no_stop_notional)
        notional = min(notional, cash * pc.max_pos_notional)
        room = cash * pc.max_gross - sum(p["notional"] for p in open_pos)
        if room <= cash * 0.01:
            skipped["gross"] += 1
            continue
        notional = min(notional, room)
        pos = {**r.to_dict(), "notional": notional}
        open_pos.append(pos)
        taken.append(pos)
    for pos in open_pos:
        cash += pos["notional"] * pos["net"]
    if not taken:
        return {"trades": 0}
    # hourly mark-to-market equity
    tk = pd.DataFrame(taken)
    idx = pd.date_range(tk["entry_time"].min(), tk["exit_time"].max(), freq="h")
    realized = pd.Series(0.0, index=idx)
    unreal = np.zeros(len(idx))
    for _, p in tk.iterrows():
        realized.loc[realized.index >= p["exit_time"]] += p["notional"] * p["net"]
        n_open = int(min(p["hold_h"], len(p["path"])))
        i0 = idx.get_indexer([p["entry_time"]])[0]
        if i0 >= 0 and n_open > 1:
            seg = int(p.get("side", 1) or 1) * (p["path"][: n_open - 1] / p["entry_px"] - 1)
            j1 = min(i0 + 1 + len(seg), len(idx))
            unreal[i0 + 1: j1] += p["notional"] * seg[: j1 - i0 - 1]
    # unrealized covers the hours a trade is open; from its exit hour on it is in `realized`
    eq = pd.Series(start + realized.to_numpy() + unreal, index=idx)
    ret = eq.pct_change().dropna()
    dd = (eq / eq.cummax() - 1).min()
    ann = math.sqrt(24 * 365)
    sharpe = ret.mean() / ret.std() * ann if ret.std() > 0 else float("nan")
    downside = ret[ret < 0].std()
    sortino = ret.mean() / downside * ann if downside and downside > 0 else float("nan")
    days = max((idx[-1] - idx[0]).total_seconds() / 86400, 1)
    return {"trades": len(tk), "skipped": skipped, "final": cash, "ret%": (cash / start - 1) * 100,
            "maxDD%": dd * 100, "sharpe": sharpe, "sortino": sortino, "days": days,
            "avg_notional": tk["notional"].mean(), "equity": eq, "taken": tk}


def bootstrap_ci(x: np.ndarray, n: int = 4000, q=(5, 95), seed: int = 7) -> tuple:
    rng = np.random.default_rng(seed)
    means = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return tuple(np.percentile(means, q))


# --------------------------------------------------------------------------- report

def evaluate_rules(events: pd.DataFrame, raw: Dict, costs: Costs, rules: List[ExitRule]) -> Dict[str, pd.DataFrame]:
    return {r.name: run_trades(events, raw, r, costs) for r in rules}


def walk_forward(by_rule: Dict[str, pd.DataFrame], split: pd.Timestamp, min_n: int = 25) -> List[dict]:
    out = []
    for fit, test, name in (("A", "B", "chọn trên nửa đầu → kiểm trên nửa sau"),
                            ("B", "A", "chọn trên nửa sau → kiểm trên nửa đầu")):
        def part(t, which):
            return t[t["entry_time"] < split] if which == "A" else t[t["entry_time"] >= split]
        scores = {k: part(t, fit)["net"].mean() for k, t in by_rule.items() if len(part(t, fit)) >= min_n}
        if not scores:
            continue
        best = max(scores, key=scores.get)
        tst = part(by_rule[best], test)
        all_test = [part(t, test)["net"].mean() for t in by_rule.values() if len(part(t, test)) >= min_n]
        out.append({"cách": name, "rule chọn": best, "TB/lệnh khi chọn%": round(scores[best] * 100, 2),
                    "TB/lệnh khi kiểm%": round(tst["net"].mean() * 100, 2), "n kiểm": len(tst),
                    "trung vị mọi rule khi kiểm%": round(float(np.median(all_test)) * 100, 2)})
    return out


def plot_equity(curves: Dict[str, pd.Series], path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=120)
    for name, eq in curves.items():
        ax.plot(eq.index, (eq - 1) * 100, label=name, linewidth=1.6)
    ax.axhline(0, color="#888", linewidth=0.8)
    ax.set_ylabel("Lãi/lỗ danh mục (%)")
    ax.set_title("Altscan HOT — đường vốn backtest (đã trừ phí, trượt giá, funding)")
    ax.legend(fontsize=8, frameon=False)
    ax.grid(alpha=0.25)
    fig.autofmt_xdate()
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="docs/ALTSCAN_BACKTEST.md")
    ap.add_argument("--img", default="docs/img/altscan_backtest_equity.png")
    a = ap.parse_args(argv)
    cfg = CFG
    data = pickle.loads(c1.CACHE.read_bytes())
    raw = data["raw"]
    panel_today = pd.read_pickle(DATA_DIR / "calib_panel.pkl")
    panel = point_in_time_tiers(panel_today, cfg)          # primary: no survivorship from today's ranking
    costs = Costs()
    rules = rule_grid()

    sets = {
        "HOT (quy tắc live)": build_events(panel, cfg),
        "chỉ X≥70": build_events(panel, cfg, mask=panel["X"] >= 70),
        "chỉ B≥85 & 24h<30%": build_events(panel, cfg, mask=(panel["B"] >= 85) & (panel["chg_24h"].fillna(0) < 30)),
    }
    ev = sets["HOT (quy tắc live)"]
    split = ev["open_time"].quantile(0.5)
    by_rule = evaluate_rules(ev, raw, costs, rules)
    rule_tab = pd.DataFrame([{"rule": k, **trade_stats(t)} for k, t in by_rule.items()]) \
        .sort_values("TB/lệnh%", ascending=False)
    best_name = rule_tab.iloc[0]["rule"]
    best_rule = next(r for r in rules if r.name == best_name)
    base_rule = next(r for r in rules if r.name == "TP20/SL10 72h")
    pair = [base_rule] if best_rule == base_rule else [base_rule, best_rule]
    wf = walk_forward(by_rule, split)
    halves = []
    for r in pair:
        t = by_rule[r.name]
        for nm, part in (("nửa đầu", t[t["entry_time"] < split]), ("nửa sau", t[t["entry_time"] >= split])):
            halves.append({"rule": r.name, "giai đoạn": nm, **trade_stats(part)})
    med = {nm: round(float(np.median([(t[t["entry_time"] < split] if nm == "nửa đầu" else t[t["entry_time"] >= split])["net"].mean()
                                      for t in by_rule.values()])) * 100, 2) for nm in ("nửa đầu", "nửa sau")}

    ev_today = build_events(panel_today, cfg)
    surv_rows = [{"universe": "top 300 tại thời điểm tín hiệu (chính)", **trade_stats(by_rule[base_rule.name])},
                 {"universe": "top 300 theo volume hôm nay (có survivorship)",
                  **trade_stats(run_trades(ev_today, raw, base_rule, costs))}]
    set_rows = []
    for nm, e in sets.items():
        for r in pair:
            set_rows.append({"tập tín hiệu": nm, "rule": r.name, **trade_stats(run_trades(e, raw, r, costs))})
    delay_rows = []
    for d in (0, 1, 2):
        delay_rows.append({"trễ (nến 1h)": d, **trade_stats(run_trades(ev, raw, best_rule, costs, delay=d))})
    cost_rows = []
    for nm, cst in (("chỉ giá (0 phí, 0 funding)", Costs(fee=0, slip_main=0, slip_small=0, funding=False)),
                    ("phí + trượt, bỏ funding", replace(costs, funding=False)),
                    ("cơ sở (phí + trượt + funding)", costs),
                    ("phí + trượt ×2, có funding", replace(costs, fee=0.001, slip_main=0.001))):
        cost_rows.append({"chi phí": nm, **trade_stats(run_trades(ev, raw, best_rule, cst))})

    pcs = {}
    for risk in (0.005, 0.01, 0.02):
        for mp in (5, 10, 15):
            pcs[f"{risk * 100:g}%/lệnh · tối đa {mp} vị thế"] = PortfolioCfg(risk=risk, max_pos=mp)
    port_rows, curves = [], {}
    for nm, pc in pcs.items():
        for r in pair:
            pr = run_portfolio(by_rule[r.name], pc)
            if not pr.get("trades"):
                continue
            port_rows.append({"cấu hình": nm, "rule": r.name, "lệnh": pr["trades"],
                              "bỏ qua (đầy/gross/lỗ ngày)": f"{pr['skipped']['full']}/{pr['skipped']['gross']}/{pr['skipped']['daily']}",
                              "lãi %": round(pr["ret%"], 1), "maxDD %": round(pr["maxDD%"], 1),
                              "Sharpe": round(pr["sharpe"], 2), "Sortino": round(pr["sortino"], 2),
                              "notional TB ×vốn": round(pr["avg_notional"], 2)})
            if nm in ("1%/lệnh · tối đa 10 vị thế", "0.5%/lệnh · tối đa 10 vị thế", "2%/lệnh · tối đa 10 vị thế"):
                curves[f"{r.name} · {nm}"] = pr["equity"]
    plot_equity(curves, Path(a.img))

    bt = by_rule[best_name]
    lo, hi = bootstrap_ci(bt["net"].to_numpy()) if len(bt) > 5 else (float("nan"), float("nan"))
    reasons = bt["reason"].value_counts().to_dict()
    span = f"{ev['open_time'].min():%Y-%m-%d} → {ev['open_time'].max():%Y-%m-%d}"
    out = [
        "# Altscan — backtest lệnh thật (Phase 1)", "",
        f"Tín hiệu HOT nhóm chính {span} (UTC), {len(ev)} tín hiệu sau cooldown {cfg.cooldown_h:g}h. "
        f"Long, vào ở giá đóng nến 1h tín hiệu. Phí taker {costs.fee * 100:g}%/chiều, trượt giá "
        f"{costs.slip_main * 100:g}%/chiều (coin nhỏ {costs.slip_small * 100:g}%), funding thực tế theo từng kỳ 8h.",
        "Trong một nến, dừng lỗ được xét trước chốt lời (bảo thủ); giá mở cửa nhảy qua mức thì khớp ở giá mở. "
        "Tạo bởi `python -m altscan.backtest`.", "",
        "## 1. So sánh quy tắc thoát lệnh (mỗi lệnh, %, sau mọi chi phí)", "",
        _md(rule_tab.head(15).reset_index(drop=True)), "",
        f"Rule tốt nhất trên toàn bộ dữ liệu: **{best_name}** · TB/lệnh {bt['net'].mean() * 100:+.2f}% "
        f"(khoảng tin cậy 90% bootstrap: {lo * 100:+.2f}% → {hi * 100:+.2f}%) · lý do thoát: {reasons}.", "",
        "## 2. Walk-forward (chống chọn quá khớp)", "",
        _md(pd.DataFrame(wf)) if wf else "Không đủ lệnh mỗi nửa.", "",
        "Đọc: nếu rule chọn trên một nửa vẫn dương ở nửa còn lại thì lợi thế có khả năng là thật; "
        "nếu âm hoặc thấp hơn trung vị các rule thì kết quả 'rule tốt nhất' chủ yếu do may.", "",
        "Rule cố định theo từng nửa (trung vị TB/lệnh của mọi rule: "
        f"nửa đầu {med['nửa đầu']:+.2f}%, nửa sau {med['nửa sau']:+.2f}%):", "", _md(pd.DataFrame(halves)), "",
        "## 3. Sai lệch survivorship", "",
        "Xếp hạng theo volume hôm nay ưu ái coin vừa pump trong tháng; bot live luôn xếp hạng tại thời điểm "
        "quét, nên dòng đầu mới là kỳ vọng thực tế.", "", _md(pd.DataFrame(surv_rows)), "",
        "## 3b. Tập tín hiệu", "", _md(pd.DataFrame(set_rows)), "",
        "## 4. Độ nhạy: vào lệnh trễ và chi phí", "", _md(pd.DataFrame(delay_rows)), "", _md(pd.DataFrame(cost_rows)), "",
        "## 5. Danh mục (vốn 1.0, ≤1× vốn/vị thế, tổng ≤3× vốn, dừng vào lệnh khi lỗ ngày ≥3%)", "",
        "Rủi ro x%/lệnh = mất x% vốn nếu chạm dừng lỗ (TP20/SL10 → mỗi lệnh dùng 10x% vốn danh nghĩa).", "",
        _md(pd.DataFrame(port_rows)), "",
        f"![Đường vốn]({Path(a.img).relative_to(Path(a.out).parent).as_posix()})", "",
        "## Giới hạn", "",
        "- Chỉ ~30 ngày (giới hạn OI của Binance), một giai đoạn thị trường; số lệnh ít nên khoảng tin cậy rộng.",
        "- Universe là coin đang thanh khoản hôm nay (survivorship). Vào lệnh ở giá đóng nến giả định khớp đủ khối lượng.",
        "- Ngưỡng HOT được chọn trên cùng dữ liệu (in-sample). Phase 2 mở rộng 6–12 tháng (Binance Vision) để kiểm ngoài mẫu.", "",
    ]
    Path(a.out).write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))
    pd.to_pickle({"by_rule": by_rule, "rule_tab": rule_tab, "events": ev}, DATA_DIR / "backtest_result.pkl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
