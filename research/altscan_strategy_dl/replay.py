"""
Portfolio replay of short D + long ép short (altscan, live from 2026-12-10) from trades_dl.csv.

    .venv/bin/python research/altscan_strategy_dl/replay.py                         # 12/2021 → now
    .venv/bin/python research/altscan_strategy_dl/replay.py --start 2025-12-10      # last 12 months
    .venv/bin/python research/altscan_strategy_dl/replay.py --start 2022-06-01 --end 2023-07-01

trades_dl.csv: one row per signal (t0 entry, t1 exit, side 1 long / −1 short, net = return after fees, slippage and
funding, res tp/sl/time/open). Backtest rows come from grid.py (short D, TP18/SL10/72h) and lgrid.py/lfac.py (long,
TP40/SL10/72h); "live" rows are VPS signals simulated on real 1h bars (live_d72.py).
Rules as the bot: notional = pct × equity (compounding), max N open, one position per coin, no new entries once the
VN-day realized PnL ≤ −day_stop × day-start equity.
"""
import argparse
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent


def replay(T: pd.DataFrame, capital=2000.0, pct=25.0, max_pos=6, day_stop=10.0):
    eq = capital
    op, rows, dk, deq, dp, peak, mdd, skip = [], [], None, capital, 0.0, capital, 0.0, 0
    vn = pd.Timedelta(hours=7)
    for r in T.itertuples():
        keep = []
        for p in op:
            if p["t1"] <= r.t0:
                eq += p["pnl"]; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1); rows.append(p)
                if (p["t1"] + vn).date() == dk:
                    dp += p["pnl"]
            else:
                keep.append(p)
        op = keep
        d = (r.t0 + vn).date()
        if d != dk:
            dk, deq, dp = d, eq, 0.0
        if len(op) >= max_pos or any(p["sym"] == r.sym for p in op) or dp <= -day_stop / 100 * deq:
            skip += 1
            continue
        n = pct / 100 * eq
        op.append({"t0": r.t0, "t1": r.t1, "sym": r.sym, "side": r.side, "net": r.net, "res": r.res, "pnl": n * r.net})
    for p in sorted(op, key=lambda p: p["t1"]):
        eq += p["pnl"]; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1); rows.append(p)
    return pd.DataFrame(rows), eq, mdd, skip


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2021-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--capital", type=float, default=2000.0)
    ap.add_argument("--pct", type=float, default=25.0)
    ap.add_argument("--max-pos", type=int, default=6)
    ap.add_argument("--day-stop", type=float, default=10.0)
    ap.add_argument("--no-long", action="store_true")
    a = ap.parse_args(argv)
    T = pd.read_csv(HERE / "trades_dl.csv", parse_dates=["t0", "t1"])
    T = T[T.t0 >= pd.Timestamp(a.start, tz="UTC")]
    if a.end:
        T = T[T.t0 < pd.Timestamp(a.end, tz="UTC")]
    if a.no_long:
        T = T[T.side < 0]
    R, eq, mdd, skip = replay(T.sort_values("t0"), a.capital, a.pct, a.max_pos, a.day_stop)
    if R.empty:
        print("no trades"); return 0
    o = R.res == "open"
    print(f"${a.capital:,.0f} → ${eq:,.0f} ({eq / a.capital - 1:+.1%}) · max DD {100 * mdd:.0f}% · {len(R)} trades "
          f"(long {(R.side > 0).sum()}, short {(R.side < 0).sum()}) · skipped {skip} · open {o.sum()}")
    for side, lab in ((1, "long "), (-1, "short")):
        x = R[(R.side == side) & ~o]
        if len(x):
            w, l = x[x.pnl > 0], x[x.pnl <= 0]
            print(f"  {lab}: {len(x)} closed · win {100 * len(w) / len(x):.0f}% · avg {100 * x.net.mean():+.2f}%/trade · "
                  f"avg win {100 * w.net.mean():+.1f}% · avg loss {100 * l.net.mean():+.1f}% · ${x.pnl.sum():+,.0f}")
    R["month"] = (R.t0 + pd.Timedelta(hours=7)).dt.strftime("%Y-%m")
    M = R.groupby("month").agg(trades=("pnl", "size"), long=("side", lambda s: int((s > 0).sum())),
                               wins=("pnl", lambda s: int((s > 0).sum())), pnl=("pnl", "sum"))
    M["cum"] = M.pnl.cumsum()
    print(M.round(0).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
