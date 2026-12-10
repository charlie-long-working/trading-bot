import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
T = pd.read_pickle(f"{SP}/variants.pkl")
NM = {"V1 backtest (không OI)": "A", "V2 bot đang chạy": "B", "V3 bot sửa (HOT đầu/6h)": "C"}

def run(X, pct=25.0, max_pos=10**9, day_stop=1e9, lev=5.0, cap=2000.0):
    eq = cap; op = []; peak = cap; mdd = 0.0; skip = 0; maxn = 0; maxlev = 0.0; n = 0; dk = None; deq = cap; dp = 0.0; ruin = False
    for r in X.itertuples():
        keep = []
        for p in op:
            if p[0] <= r.t0:
                eq += p[2]; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
                if (p[0] + pd.Timedelta(hours=7)).date() == dk: dp += p[2]
            else: keep.append(p)
        op = keep
        if eq <= cap * 0.02: ruin = True; break
        d = (r.t0 + pd.Timedelta(hours=7)).date()
        if d != dk: dk, deq, dp = d, eq, 0.0
        notl = pct / 100 * eq
        used = sum(p[3] for p in op)
        if len(op) >= max_pos or any(p[1] == r.sym for p in op) or dp <= -day_stop / 100 * deq or used + notl > lev * eq:
            skip += 1; continue
        op.append((r.t1, r.sym, notl * r.net, notl)); n += 1
        maxn = max(maxn, len(op)); maxlev = max(maxlev, (used + notl) / eq)
    for p in sorted(op):
        eq += p[2]; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    return eq, mdd, n, skip, maxn, maxlev, ruin

W = (("2021-01-01", None, "12/2021→12/2026"), ("2025-12-03", None, "12 tháng"), ("2026-06-03", None, "6 tháng"),
     ("2026-09-03", None, "3 tháng"), ("2022-01-01", "2023-01-01", "2022"), ("2023-01-01", "2024-01-01", "2023"),
     ("2024-01-01", "2025-01-01", "2024"), ("2025-01-01", "2026-01-01", "2025"))
def sl(X, a, b):
    return X[(X.t0 >= pd.Timestamp(a, tz="UTC")) & ((X.t0 < pd.Timestamp(b, tz="UTC")) if b else True)]
for pct in (25.0, 10.0):
    print(f"\n===== {pct:g}% vốn/lệnh · KHÔNG giới hạn số lệnh · KHÔNG dừng ngày · tổng vị thế ≤ 5× vốn (đòn bẩy sàn)")
    for a, b, wn in W:
        out = []
        for k, X in T.items():
            eq, mdd, n, skip, maxn, maxlev, ruin = run(sl(X, a, b), pct)
            out.append(f"{NM[k]}: {n} lệnh ${eq:,.0f} ({eq/2000-1:+.0%}) DD {100*mdd:.0f}% đồng thời≤{maxn} bỏ {skip}" + (" CHÁY" if ruin else ""))
        print(f"{wn:16s} | " + " | ".join(out))
    for months in (3, 6, 9):
        line = []
        for k, X in T.items():
            r = np.array([run(X[(X.t0 >= st) & (X.t0 < st + pd.DateOffset(months=months))], pct)[0] / 2000 - 1
                          for st in pd.date_range("2022-01-01", pd.Timestamp("2026-12-03") - pd.DateOffset(months=months), freq="14D", tz="UTC")])
            line.append(f"{NM[k]}: TV {100*np.median(r):+.0f}% dương {100*(r>0).mean():.0f}% tệ nhất {100*r.min():+.0f}%")
        print(f"cuốn chiếu {months} tháng | " + " | ".join(line))
print("\n===== tham chiếu: 25%, tối đa 6, dừng ngày 10% (như bot)")
for a, b, wn in W[:4]:
    print(f"{wn:16s} | " + " | ".join(f"{NM[k]}: ${run(sl(X, a, b), 25, 6, 10)[0]:,.0f} DD {100*run(sl(X, a, b), 25, 6, 10)[1]:.0f}%" for k, X in T.items()))
