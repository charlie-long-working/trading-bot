"""
Quant lab report: walk-forward / holdout validation, regime + calendar breakdown, correlations, portfolio.

    PYTHONPATH=. .venv/bin/python -m altscan.lab_report     # → docs/QUANT_LAB.md + docs/img/quantlab_*.png

Reads data/altscan/lab_results.pkl (altscan.lab_run). All returns are daily, net of fee, slippage, funding.
"""

from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from altscan.config import DATA_DIR
from altscan.lab_engine import Lab, metrics, sharpe, vol_target, walk_forward
from altscan.lab_run import load_results
from altscan.lab_strats import ALT_EXCL, FAMILIES

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "QUANT_LAB.md"
IMG = ROOT / "docs" / "img"
START, END = pd.Timestamp("2021-03-01", tz="UTC"), pd.Timestamp("2026-12-06", tz="UTC")
HOLDOUT = pd.Timestamp("2025-01-01", tz="UTC")
OUT_PKL = DATA_DIR / "lab_oos.pkl"


def regimes(lab: Lab) -> pd.DataFrame:
    dc = lab.daily_close
    b = dc["BTCUSDT"]
    s50, s200 = b.rolling(50).mean(), b.rolling(200).mean()
    trend = np.where((b > s200) & (s50 > s200), "BTC tăng", np.where((b < s200) & (s50 < s200), "BTC giảm", "Chuyển tiếp"))
    U = lab.universe(52)
    U[list(ALT_EXCL)] = False
    r30 = dc / dc.shift(30) - 1
    alt30 = r30.where(U).median(1)
    spread = alt30 - r30["BTCUSDT"]
    alt = np.where(spread > 0.05, "Alt mạnh hơn BTC", np.where(spread < -0.10, "Alt yếu hơn BTC", "Alt ≈ BTC"))
    rv = np.log(b).diff().rolling(30).std() * np.sqrt(365)
    q = rv.expanding(180).quantile(0.33), rv.expanding(180).quantile(0.67)
    vol = np.where(rv < q[0], "Vol thấp", np.where(rv > q[1], "Vol cao", "Vol vừa"))
    chop = (r30["BTCUSDT"].abs() < 0.05)
    out = pd.DataFrame({"trend": trend, "alt": alt, "vol": vol, "chop": np.where(chop, "Đi ngang (BTC 30d < ±5%)", "Có xu hướng")}, index=dc.index)
    out["btc_ret"] = b.pct_change(fill_method=None).shift(-1)  # return of the day that starts at this 00:00
    return out


def fmt_table(df: pd.DataFrame) -> str:
    df = df.copy()
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join([df.index.name or ""] + cols) + " |", "|" + "---|" * (len(cols) + 1)]
    for i, row in df.iterrows():
        vals = []
        for v in row:
            if isinstance(v, float):
                vals.append("" if np.isnan(v) else f"{v:.2f}".rstrip("0").rstrip("."))
            else:
                vals.append(str(v))
        lines.append("| " + " | ".join([str(i)] + vals) + " |")
    return "\n".join(lines)


# sub-groups whose variants are averaged into one "ensemble" (no parameter selection at all)
GROUP = {
    "ts_trend": lambda k: k.split()[0],
    "pairs_zscore": lambda k: k.split()[0],
    "funding_fade": lambda k: k.split()[0],
    "btc_hours": lambda k: k.split()[1],
    "pump_fade": lambda k: "hedged" if "hedged" in k else "trần",
    "new_listing_short": lambda k: "hedged" if "hedged" in k else "trần",
    "alt_btc_switch": lambda k: k.split()[1],
}


def ensembles(rets: dict) -> dict:
    out = {}
    for fam, d in rets.items():
        key = GROUP.get(fam, lambda k: "")
        groups = {}
        for k, v in d.items():
            groups.setdefault(key(k), []).append(v)
        for g, vs in groups.items():
            out[f"{fam}{':' + g if g else ''}"] = pd.concat(vs, axis=1).mean(1)
    return out


def ann(r: pd.Series) -> float:
    return 100 * r.mean() * 365 if len(r) > 10 else np.nan


SHOW = ["cash_and_carry_okx", "cash_and_carry", "xs_momentum_okx", "ts_trend:BTC", "ts_trend:ETH", "ts_trend:top20", "xs_momentum", "new_listing_short:hedged",
        "alt_btc_switch:ls", "funding_carry_ls", "funding_fade:short", "pump_fade:trần", "pairs_zscore:majors", "xs_reversal"]
LABEL = {
    "cash_and_carry_okx": "Cash & carry (coin có spot+swap OKX)", "xs_momentum_okx": "Momentum chéo (coin có trên OKX)",
    "cash_and_carry": "Cash & carry (mọi coin top 50 Binance)", "ts_trend:BTC": "Trend BTC", "ts_trend:ETH": "Trend ETH", "ts_trend:top20": "Trend rổ top 20",
    "xs_momentum": "Momentum chéo", "new_listing_short:hedged": "Short coin mới (hedge BTC)", "alt_btc_switch:ls": "Đổi alt/BTC",
    "funding_carry_ls": "Carry funding chéo", "funding_fade:short": "Short funding cực đoan", "pump_fade:trần": "Short coin pump 24h",
    "pairs_zscore:majors": "Cặp đôi majors", "xs_reversal": "Đảo chiều ngắn hạn", "BTC_hold": "Giữ BTC",
}
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def _plot_equity(series: dict, path: Path, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=150)
    for (name, r), col in zip(series.items(), COLORS):
        eq = (1 + r.fillna(0)).cumprod()
        ax.plot(eq.index, eq.values, lw=2, color=col, label=name)
        ax.annotate(name, (eq.index[-1], eq.values[-1]), xytext=(4, 0), textcoords="offset points", fontsize=8, color="#333", va="center")
    ax.set_yscale("log")
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator
    ax.yaxis.set_major_locator(FixedLocator([0.5, 0.7, 1, 1.5, 2, 3, 5]))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}×"))
    ax.axvline(HOLDOUT, color="#999", lw=1, ls="--")
    ax.text(HOLDOUT, ax.get_ylim()[1], " holdout →", fontsize=8, color="#555", va="top")
    ax.grid(axis="y", color="#e5e5e5", lw=0.8)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.set_title(title, fontsize=11, loc="left")
    ax.set_ylabel("× vốn (log)")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _plot_corr(C: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("div", ["#1757ac", "#f2f2f2", "#c0392b"])
    fig, ax = plt.subplots(figsize=(8.5, 7), dpi=150)
    ax.imshow(C.values, cmap=cmap, vmin=-1, vmax=1)
    lab = [LABEL.get(c, c) for c in C.columns]
    ax.set_xticks(range(len(lab)), lab, rotation=60, ha="right", fontsize=8)
    ax.set_yticks(range(len(lab)), lab, fontsize=8)
    for i in range(len(lab)):
        for j in range(len(lab)):
            ax.text(j, i, f"{C.values[i, j]:.2f}", ha="center", va="center", fontsize=6.5, color="#222")
    ax.set_title("Tương quan lợi nhuận ngày (2021-03 → 2026-12)", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _t(df: pd.DataFrame, rename: bool = True) -> str:
    df = df.copy()
    if rename:
        df.index = [LABEL.get(i, i) for i in df.index]
    return fmt_table(df)


def main() -> int:
    lab = Lab.open()
    R = load_results()
    reg = regimes(lab)
    rets = {f: {k: v["ret"][(v.index >= START) & (v.index < END)] for k, v in d.items()} for f, d in R.items()}
    E = ensembles(rets)
    btc = reg["btc_ret"].reindex(next(iter(E.values())).index)

    # 1) families: variants, best/median in-sample, WF pick-best, design→holdout of the no-selection ensemble
    fam_rows = []
    wf_all = {}
    for fam, d in rets.items():
        full = [sharpe(v) for v in d.values()]
        wf, _ = walk_forward(d)
        wf_all[fam] = wf
        mw = metrics(wf)
        fam_rows.append({"_f": fam, "chiến lược": FAMILIES[fam][0], "số biến thể": len(d),
                         "SR tốt nhất": round(np.nanmax(full), 2), "SR trung vị": round(float(np.nanmedian(full)), 2),
                         "WF SR": mw.get("sharpe"), "WF %/năm": mw.get("ann%")})
    F = pd.DataFrame(fam_rows).set_index("_f").drop(columns=[]).sort_values("SR trung vị", ascending=False)
    F.index.name = "họ"

    ens_rows = []
    for name, r in E.items():
        md, mh, mf = metrics(r[r.index < HOLDOUT]), metrics(r[r.index >= HOLDOUT]), metrics(r)
        led_cost = []
        ens_rows.append({"_n": name, "SR 21–24": md.get("sharpe"), "%/năm 21–24": md.get("ann%"),
                         "SR 25–26": mh.get("sharpe"), "%/năm 25–26": mh.get("ann%"), "DD% 25–26": mh.get("maxdd%"),
                         "SR cả kỳ": mf.get("sharpe"), "t": mf.get("t"), "DD% cả kỳ": mf.get("maxdd%")})
    ENS = pd.DataFrame(ens_rows).set_index("_n").sort_values("SR 21–24", ascending=False)
    ENS.index.name = "ensemble (TB mọi biến thể)"

    # 2) cost stress ×2
    R2 = {f: {k: (v.ret + v.cost)[(v.index >= START) & (v.index < END)] for k, v in d.items()} for f, d in R.items()}
    E2 = ensembles(R2)
    stress = pd.DataFrame({n: {"SR phí thường": metrics(E[n]).get("sharpe"), "SR phí ×2": metrics(E2[n]).get("sharpe"),
                               "%/năm phí ×2": metrics(E2[n]).get("ann%")} for n in SHOW}).T
    stress.index.name = "chiến lược"

    # 3) P&L decomposition of the ensembles (price / funding / cost, %/year at 1× gross)
    dec = {}
    for n in SHOW:
        fam, _, g = n.partition(":")
        key = GROUP.get(fam, lambda k: "")
        leds = [v[(v.index >= START) & (v.index < END)] for k, v in R[fam].items() if key(k) == g]
        L = sum(leds) / len(leds)
        dec[n] = {"giá": L.gross.mean() * 36500, "funding": L.fund.mean() * 36500, "phí+trượt": L.cost.mean() * 36500,
                  "gross TB": (L.long + L.short).mean()}
    DEC = pd.DataFrame(dec).T.round(1)
    DEC.index.name = "chiến lược"

    # 4) regimes / calendar / years (ensembles)
    O = pd.DataFrame({n: E[n] for n in SHOW})
    O["BTC_hold"] = btc
    def by(key):
        lab_ = reg[key].reindex(O.index)
        g = O.groupby(lab_)
        t = (g.mean() * 36500).round(0).T
        cnt = g.size()
        t.columns = [f"{c} ({cnt[c]}d)" for c in t.columns]
        t.index.name = "%/năm"
        return t
    regs = {k: by(k) for k in ("trend", "alt", "vol", "chop")}
    yr = (O.groupby(O.index.year).sum() * 100).round(0).T
    yr.index.name = "% theo năm"
    mo = (O.groupby(O.index.month).mean() * 36500).round(0).T
    mo.index.name = "%/năm theo tháng"
    wd = (O.groupby(O.index.dayofweek).mean() * 36500).round(0).T
    wd.columns = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    wd.index.name = "%/năm theo thứ (UTC)"

    # 5) BTC hour-of-day (descriptive): mean bp per UTC hour per year
    c = lab.close["BTCUSDT"]
    hr = c.pct_change(fill_method=None)
    hr = hr[(hr.index >= START) & (hr.index < END)]
    H = (hr.groupby([hr.index.year, hr.index.hour]).mean() * 1e4).unstack(0).round(1)
    H["dương/6 năm"] = (H > 0).sum(1)
    H["TB bp"] = (hr.groupby(hr.index.hour).mean() * 1e4).round(1)
    H.index = [f"{h:02d} UTC ({(h + 7) % 24:02d} VN)" for h in H.index]
    H.index.name = "giờ"

    # 6) correlation (ensembles) + BTC-crash days
    C = O.corr().round(2)
    down = (O[btc < -0.03].mean() * 100).round(2)

    # 7) portfolios: rule fixed before the holdout = ensembles with SR 21–24 > 0.3 (directional ones vol-targeted)
    untradeable = {"cash_and_carry", "xs_momentum"}  # Binance-only coins, no OKX spot/swap → reference only
    rule = [n for n in ENS.index if (ENS.loc[n, "SR 21–24"] or -9) > 0.3 and n not in untradeable]
    direc = [n for n in rule if not n.startswith("cash_and_carry")]
    VT = {n: vol_target(E[n], 0.20) for n in E}
    P = {}
    P["A: luật chọn trên 2021–24"] = pd.DataFrame({n: VT[n] for n in direc}).mean(1)
    P["B: trend BTC + trend ETH + momentum OKX"] = pd.DataFrame({n: VT[n] for n in ("ts_trend:BTC", "ts_trend:ETH", "xs_momentum_okx")}).mean(1)
    P["Giữ BTC"] = btc.fillna(0)
    prow = {}
    for k, r in P.items():
        r = r[r.index >= pd.Timestamp("2021-06-01", tz="UTC")]
        m, mh = metrics(r), metrics(r[r.index >= HOLDOUT])
        prow[k] = {"%/năm": m.get("ann%"), "vol%": m.get("vol%"), "SR": m.get("sharpe"), "DD%": m.get("maxdd%"),
                   "SR 25–26": mh.get("sharpe"), "%/năm 25–26": mh.get("ann%"), "DD% 25–26": mh.get("maxdd%")}
    PT = pd.DataFrame(prow).T
    PT.index.name = "danh mục"
    pyr = pd.DataFrame({k: (r.groupby(r.index.year).sum() * 100).round(0) for k, r in P.items()}).T
    pyr.index.name = "% theo năm"

    IMG.mkdir(parents=True, exist_ok=True)
    _plot_equity({LABEL[n]: E[n] for n in ("ts_trend:BTC", "ts_trend:ETH", "xs_momentum_okx", "cash_and_carry_okx")}
                 | {"Danh mục B (vol 20%)": P["B: trend BTC + trend ETH + momentum OKX"]}, IMG / "quantlab_equity.png",
                 "Đường vốn (ensemble, đã trừ phí/trượt/funding, 1× gross)")
    _plot_corr(C, IMG / "quantlab_corr.png")

    with open(OUT_PKL, "wb") as fh:
        pickle.dump({"F": F, "ENS": ENS, "E": E, "O": O, "C": C, "P": P, "PT": PT, "DEC": DEC, "stress": stress,
                     "regs": regs, "yr": yr, "mo": mo, "wd": wd, "H": H, "down": down, "pyr": pyr, "wf": wf_all}, fh)
    write_doc(F, ENS, stress, DEC, regs, yr, mo, wd, H, C, down, PT, pyr, rule, direc)
    print(DOC)
    return 0


def write_doc(F, ENS, stress, DEC, regs, yr, mo, wd, H, C, down, PT, pyr, rule, direc) -> None:
    from altscan.lab_doc import render
    DOC.write_text(render(locals(), fmt_table, _t, LABEL), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
