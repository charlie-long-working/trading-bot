"""Smart-money and entry-timing study on the backtest-faithful short D / long Q events (variants V1)."""
import io, pickle, sys, time, zipfile, warnings; warnings.filterwarnings("ignore")
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, requests
sys.path.insert(0, ".")
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
A = pd.read_pickle(f"{SP}/variants.pkl")["V1 backtest (không OI)"].reset_index(drop=True)
A["t"] = A.t0 - pd.Timedelta(hours=1)
cache = f"{SP}/smart_metrics.pkl"
try:
    M = pd.read_pickle(cache)
except FileNotFoundError:
    keys = set()
    for s, t in zip(A.sym, A.t):
        keys.add((s, f"{t:%Y-%m-%d}")); keys.add((s, f"{t - pd.Timedelta(days=1):%Y-%m-%d}"))
    V = "https://data.binance.vision/data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
    S = requests.Session(); S.trust_env = False
    def get(k):
        for _ in range(3):
            try:
                r = S.get(V.format(s=k[0], d=k[1]), timeout=30)
                if r.status_code == 404: return k, None
                if r.status_code == 200:
                    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                        m = pd.read_csv(z.open(z.namelist()[0]))
                    m["ts"] = pd.to_datetime(m["create_time"], utc=True)
                    return k, m.sort_values("ts")
            except Exception:
                time.sleep(2)
        return k, None
    with ThreadPoolExecutor(32) as p:
        M = dict(p.map(get, sorted(keys)))
    pd.to_pickle(M, cache)
COLS = {"count_long_short_ratio": "ls", "count_toptrader_long_short_ratio": "top_acc",
        "sum_toptrader_long_short_ratio": "top_pos", "sum_taker_long_short_vol_ratio": "taker"}
feat = []
for s, t, te in zip(A.sym, A.t, A.t0):
    parts = [M.get((s, f"{t - pd.Timedelta(days=1):%Y-%m-%d}")), M.get((s, f"{t:%Y-%m-%d}"))]
    parts = [p for p in parts if p is not None]
    if not parts:
        feat.append({}); continue
    m = pd.concat(parts).drop_duplicates("ts").set_index("ts").sort_index()
    m = m[m.index <= te]
    if m.empty:
        feat.append({}); continue
    f = {v: float(m[k].iloc[-1]) for k, v in COLS.items() if k in m}
    w1, w4 = m[m.index > te - pd.Timedelta(hours=1)], m[m.index > te - pd.Timedelta(hours=4)]
    f["taker_1h"] = float(w1["sum_taker_long_short_vol_ratio"].mean())
    f["taker_4h"] = float(w4["sum_taker_long_short_vol_ratio"].mean())
    old = m[m.index <= te - pd.Timedelta(hours=4)]
    if len(old):
        f["top_pos_chg4h"] = (f["top_pos"] / float(old["sum_toptrader_long_short_ratio"].iloc[-1]) - 1) * 100
        f["ls_chg4h"] = (f["ls"] / float(old["count_long_short_ratio"].iloc[-1]) - 1) * 100
    feat.append(f)
F = pd.concat([A, pd.DataFrame(feat)], axis=1)
F["smart_div"] = F.top_pos / F.ls            # top traders' position ratio relative to the crowd
fund = []
for s, g in F.groupby("sym"):
    x = pd.read_pickle(DATA_DIR / "cycles_feat" / f"{s}.pkl")
    fund.append(pd.Series(x["funding"].reindex(g.t).to_numpy(), index=g.index))
F["funding"] = pd.concat(fund) * 100
F["h1"] = F.t0 < pd.Timestamp("2024-06-01", tz="UTC")
F.to_pickle(f"{SP}/smart_feat.pkl")

def tab(side, col, q=4):
    x = F[(F.side == side) & F[col].notna()].copy()
    x["b"] = pd.qcut(x[col], q, duplicates="drop")
    g = x.groupby("b").agg(n=("net", "size"), TB=("net", "mean"), thắng=("net", lambda v: (v > 0).mean()))
    g["21-24"] = x[x.h1].groupby("b").net.mean(); g["24-26"] = x[~x.h1].groupby("b").net.mean()
    g[["TB", "21-24", "24-26"]] *= 100; g["thắng"] *= 100
    print(f"\n{'SHORT D' if side < 0 else 'LONG Q'} theo {col}"); print(g.round(2).to_string())
for side in (-1, 1):
    for c in ("top_pos", "top_acc", "smart_div", "top_pos_chg4h", "ls_chg4h", "taker_1h", "taker_4h", "funding"):
        tab(side, c, 4 if side < 0 else 3)
