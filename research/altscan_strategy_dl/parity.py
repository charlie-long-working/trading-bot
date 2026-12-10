"""Live scan path (scan.py backtest-style scores) vs the 2021-26 study scores, on real history at past hours."""
import glob, pickle, sys, warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
sys.path.insert(0, ".")
from altscan.features import add_btc_context, hourly_features, snapshot_rs_rank
from altscan.score import score_frame
from altscan.cycles import FEAT, VDIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
H = pd.read_pickle(f"{SP}/cand_scored.pkl")
qv = {f.split("/")[-1][:-4]: pd.read_pickle(f)["qv24"] for f in glob.glob(str(FEAT / "*USDT.pkl"))}
QV = pd.DataFrame(qv)
btc = pickle.loads((VDIR / "BTCUSDT.pkl").read_bytes())
res = []
for T in pd.to_datetime(sys.argv[1:], utc=True):
    q = QV.loc[T].dropna(); rk = q.rank(ascending=False, method="first")
    main = list(q[(rk <= 300) & (q >= 2e6)].index)
    now = T + pd.Timedelta(hours=1, seconds=10)
    bk = btc["kl"][btc["kl"].open_time <= T + pd.Timedelta(hours=1)]
    bf = hourly_features(bk, None, btc["fu"], now=now)
    rows = {}
    for s in main:
        d = pickle.loads((VDIR / f"{s}.pkl").read_bytes())
        kl = d["kl"].sort_values("open_time").drop_duplicates("open_time")
        kl = kl[kl.open_time <= T + pd.Timedelta(hours=1)].tail(499)      # live fetches 499 1h bars incl. forming
        if len(kl) < 200:
            continue
        f = add_btc_context(hourly_features(kl, None, d["fu"], now=now), bf)
        fc = f[f["closed"]]
        if len(fc) and fc.index[-1] == T:
            rows[s] = fc.iloc[-1]
    bt = pd.DataFrame(rows).T
    bt = bt.apply(pd.to_numeric, errors="ignore")
    bt["rs_rank"] = snapshot_rs_rank(bt, main=pd.Series(True, index=bt.index))
    for c in ("oi_chg_1h", "oi_chg_4h", "oi_chg_24h"):
        bt[c] = np.nan
    sb = score_frame(bt, tags=False)
    h = H[H.t == T].set_index("sym")
    j = h[["B", "X"]].join(sb[["B", "X"]], rsuffix="_live", how="inner")
    hot_s = ((j.B >= 85) | (j.X >= 70)); hot_l = ((j.B_live >= 85) | (j.X_live >= 70))
    res.append((str(T), len(bt), len(j), float((j.B - j.B_live).abs().max()), float((j.X - j.X_live).abs().max()),
                int(hot_s.sum()), int(hot_l.sum()), int((hot_s != hot_l).sum())))
print(pd.DataFrame(res, columns=["giờ", "coin main", "so được", "lệch B max", "lệch X max", "HOT study", "HOT live", "khác"]).to_string(index=False))
