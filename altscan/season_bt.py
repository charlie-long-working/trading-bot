"""Backtest bộ lọc mùa (altscan.seasons) trên lệnh giả lập 2021–26 (data/altscan/cycles_result.pkl): có lọc vs không lọc.
    PYTHONPATH=. .venv/bin/python -m altscan.season_bt
"""
import pandas as pd, numpy as np
from altscan.lab_engine import Lab
from altscan.lab_seasons import seasons
from altscan.lab_alts import context
lab=Lab.open(); dc=lab.daily_close
se=seasons(dc,50,200); C=context(lab); fund=C["_fund7"]
tr=pd.read_pickle("data/altscan/cycles_result.pkl")["trades"]
L=tr[(tr.strategy=="HOT long (không OI)")&(tr.rule=="TP20/SL10 72h")].copy()
R=tr[tr.strategy.str.startswith("R:")].copy()
for x in (L,R):
    d=x.entry_time.dt.floor("D")
    x["s"]=se.reindex(d).to_numpy(); x["f"]=fund.reindex(d).to_numpy()
L["ok"]=L.s.isin(["Thu","Đông"])|(L.f< -2)
R["ok"]=R.s.isin(["Hạ","Đông"])
L["side"]="long"; R["side"]="short"
A=pd.concat([L,R]).dropna(subset=["s"]).sort_values("entry_time")
A["half"]=np.where(A.entry_time<pd.Timestamp("2025-01-01",tz="UTC"),"2021–24","2025–26")
def m(x):
    n=len(x); r=x.net
    days=(A.entry_time.max()-A.entry_time.min()).days
    dm=x.groupby(x.entry_time.dt.floor("D")).net.mean()
    eq=r.cumsum()*100; dd=(eq-eq.cummax()).min()
    # bootstrap CI90 by day
    rng=np.random.default_rng(0); g=[v.to_numpy() for _,v in x.groupby(x.entry_time.dt.floor("D")).net]
    bs=[np.concatenate([g[i] for i in rng.integers(0,len(g),len(g))]).mean()*100 for _ in range(400)] if len(g)>5 else [np.nan]
    return pd.Series({"lệnh":n,"lệnh/ngày":round(n/days,2),"win%":round(100*(r>0).mean(),0),"TB%/lệnh":round(100*r.mean(),2),
        "CI90":f"{np.percentile(bs,5):+.2f}…{np.percentile(bs,95):+.2f}","tổng %":round(100*r.sum(),0),"DD tổng %":round(dd,0)})
rows={}
for side in ["long","short","cả hai"]:
    x=A if side=="cả hai" else A[A.side==side]
    rows[(side,"không lọc")]=m(x); rows[(side,"lọc mùa")]=m(x[x.ok]); rows[(side,"bị chặn")]=m(x[~x.ok])
T=pd.DataFrame(rows).T; print(T.to_string())
print()
H={}
for side in ["long","short","cả hai"]:
    x=A if side=="cả hai" else A[A.side==side]
    for half in ["2021–24","2025–26"]:
        y=x[x.half==half]
        H[(side,half)]={"không lọc %/lệnh":round(100*y.net.mean(),2),"lọc mùa %/lệnh":round(100*y[y.ok].net.mean(),2),"giữ lại %":round(100*y.ok.mean(),0)}
print(pd.DataFrame(H).T.to_string()); print()
Y=A.assign(y=A.entry_time.dt.year)
print(pd.DataFrame({"không lọc":Y.groupby(["y","side"]).net.sum()*100,"lọc mùa":Y[Y.ok].groupby(["y","side"]).net.sum()*100}).round(0).unstack("side").to_string())
