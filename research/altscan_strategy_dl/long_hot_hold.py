"""Long HOT: how long to hold? Time exits 3h…72h with / without TP-SL, 12/2021 → 12/2026.
Events = first HOT hour per coin per 6h, live scoring (with OI) and backtest scoring (without OI)."""
import os, pickle, sys, warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
sys.path.insert(0, ".")
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
SP = os.environ.get("LAB_DIR", "data/altscan/lab")
H = pd.read_pickle(f"{SP}/cand_scored.pkl")

def first(hot):
    out = []
    for s, g in H[H[hot]].sort_values("t").groupby("sym"):
        last = None
        for i, t in zip(g.index, g.t):
            if last is None or t - last >= pd.Timedelta(hours=6):
                out.append(i); last = t
    return H.loc[out]

RULES = {}
for h in (3, 6, 12, 24, 48, 72):
    RULES[f"giữ {h}h, không TP/SL"] = ExitRule("t", sl_pct=None, tp_pct=None, max_hold_h=h)
    RULES[f"giữ {h}h, SL −10%"] = ExitRule("s", sl_pct=10, tp_pct=None, max_hold_h=h)
for tp, sl, h in ((5, 5, 6), (10, 5, 6), (10, 10, 12), (10, 5, 24), (15, 10, 24), (20, 10, 24), (20, 10, 72), (30, 10, 72)):
    RULES[f"TP +{tp}% / SL −{sl}% / {h}h"] = ExitRule("ts", sl_pct=sl, tp_pct=tp, max_hold_h=h)
C = Costs()

def run(E):
    rows = []
    for s, g in E.groupby("sym"):
        p = DATA_DIR / "hist_vision" / f"{s}.pkl"
        if not p.exists():
            continue
        d = pickle.loads(p.read_bytes())
        k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
        for e in g.itertuples():
            i0 = np.searchsorted(ot, (e.t + pd.Timedelta(hours=1)).to_datetime64())
            if i0 < 1 or i0 + 72 > len(k):
                continue
            px0, bars = float(k.close.iloc[i0 - 1]), k.iloc[i0:i0 + 72]
            r = {"t": e.t, "sym": s, "up6": (bars.high.iloc[:6].max() / px0 - 1) * 100}
            for nm, rule in RULES.items():
                r[nm] = simulate_trade(px0, 0, bars, d["fu"], rule, C, C.slip_main, side=1)["net"] * 100
            rows.append(r)
    return pd.DataFrame(rows)

for hot, lab in (("hot_live", "HOT kiểu bot thật (có OI)"), ("hot_bt", "HOT kiểu backtest (không OI)")):
    cache = f"{SP}/hold_{hot}.pkl"
    R = pd.read_pickle(cache) if os.path.exists(cache) else run(first(hot))
    R.to_pickle(cache)
    R["y"] = R.t.dt.year
    p1 = R.t < pd.Timestamp("2024-06-01", tz="UTC")
    m12 = R.t >= R.t.max() - pd.Timedelta(days=365)
    m6 = R.t >= R.t.max() - pd.Timedelta(days=182)
    print(f"\n===== {lab}: {len(R)} lệnh ({len(R) / 5:.0f}/năm) · đỉnh trong 6h đầu TB +{R.up6.mean():.1f}%, "
          f"{(R.up6 >= 5).mean():.0%} lệnh từng lên ≥ +5%")
    print(f"{'cách thoát':28s} {'TB/lệnh':>8s} {'thắng':>6s} | {'21-24':>6s} {'24-26':>6s} {'12th':>6s} {'6th':>6s} | năm dương  "
          + " ".join(f"{y}" for y in sorted(R.y.unique())))
    for nm in RULES:
        x = R[nm]
        yr = R.groupby("y")[nm].mean()
        print(f"{nm:28s} {x.mean():+7.2f}% {(x > 0).mean():6.0%} | {x[p1].mean():+6.2f} {x[~p1].mean():+6.2f} "
              f"{x[m12].mean():+6.2f} {x[m6].mean():+6.2f} | {(yr > 0).sum()}/{len(yr)}       "
              + " ".join(f"{v:+5.1f}" for v in yr))
