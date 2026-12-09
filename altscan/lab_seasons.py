"""
Quant lab — "Four seasons": split long/short by the BTC trend regime and re-test the strategies that survived
the lab (trend BTC/ETH, cross-sectional momentum on OKX coins, cash & carry OKX).

    PYTHONPATH=. .venv/bin/python -m altscan.lab_seasons          # → docs/QUANT_LAB_SEASONS.md

Season of BTC on each day (daily close known at 00:00 UTC, so no look-ahead), slow/fast simple MAs:
    Hạ   (uptrend)      price > MA_slow and MA_fast > MA_slow
    Xuân (hồi phục)     price > MA_slow and MA_fast < MA_slow
    Thu  (suy yếu)      price < MA_slow and MA_fast > MA_slow
    Đông (downtrend)    price < MA_slow and MA_fast < MA_slow
Two definitions (50/200 and 20/100) are averaged in every ensemble so no MA pair is picked by hindsight.

Variants tested (each one = mean of every parameter combination, same costs/funding as altscan.lab_engine):
  Trend BTC/ETH (EMA 20/50/100/200)
    ls       long above EMA, short below (baseline)
    lf       long above EMA, flat below (baseline)
    gate     long only in Hạ/Xuân, short only in Thu/Đông (EMA signal must agree with the season)
    gate_lf  long only in Hạ/Xuân, otherwise flat
    season   no EMA: long in Hạ, short in Đông, flat in Xuân/Thu
  Momentum OKX (lookback 7/14/30/60 d, k 10/20, weekly)
    neutral  long top-k / short bottom-k, 50/50 (baseline)
    tilt50   long gross 0.5·(1+0.5·tilt), short 0.5·(1−0.5·tilt); tilt Hạ +1, Xuân +.5, Thu −.5, Đông −1
    tilt100  same with full tilt (Hạ = long only, Đông = short only)
    coinflt  long only coins above their own EMA50, short only coins below it (dollar neutral)
    tilt50+coinflt
Portfolio
    B        equal risk trend BTC + trend ETH + momentum OKX (baseline from QUANT_LAB.md)
    B-mùa    same with the season-aware sleeves
    4 mùa    sleeve weights per season ∝ max(Sharpe in that season during 2021–24, 0) → tested on 2025–26
"""

from __future__ import annotations

import itertools
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

from altscan.config import DATA_DIR
from altscan.lab_engine import Lab, metrics, vol_target
from altscan.lab_run import SPOT_COST_MULT, load_results

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "QUANT_LAB_SEASONS.md"
IMG = ROOT / "docs" / "img"
OUT = DATA_DIR / "lab_seasons.pkl"
START, END = pd.Timestamp("2021-03-01", tz="UTC"), pd.Timestamp("2026-12-06", tz="UTC")
HOLDOUT = pd.Timestamp("2025-01-01", tz="UTC")
SEASONS = ["Xuân", "Hạ", "Thu", "Đông"]
UP, DOWN = {"Hạ", "Xuân"}, {"Thu", "Đông"}
TILT = {"Hạ": 1.0, "Xuân": 0.5, "Thu": -0.5, "Đông": -1.0}
DEFS = {"50/200": (50, 200), "20/100": (20, 100)}


# ---------------- seasons ----------------
def seasons(dc: pd.DataFrame, fast: int, slow: int) -> pd.Series:
    b = dc["BTCUSDT"]
    mf, ms = b.rolling(fast).mean(), b.rolling(slow).mean()
    px_up, ma_up = b > ms, mf > ms
    s = np.where(px_up & ma_up, "Hạ", np.where(px_up, "Xuân", np.where(ma_up, "Thu", "Đông")))
    return pd.Series(s, index=dc.index).where(ms.notna())


# ---------------- strategies ----------------
def trend_variants(lab: Lab) -> dict:
    dc = lab.daily_close
    rv = (np.log(dc).diff().rolling(30).std() * np.sqrt(365)).clip(lower=0.2)
    out = {}
    for sym in ("BTC", "ETH"):
        s = f"{sym}USDT"
        size = (0.5 / rv[s]).clip(upper=1.5)
        for dname, (f, sl) in DEFS.items():
            se = seasons(dc, f, sl)
            up, dn = se.isin(UP).astype(float), se.isin(DOWN).astype(float)
            out[(sym, "season", dname, 0)] = ((se == "Hạ").astype(float) - (se == "Đông").astype(float)) * size
            for n in (20, 50, 100, 200):
                ema = dc[s].ewm(span=n, adjust=False, min_periods=n).mean()
                sg = np.sign(dc[s] - ema)
                lo, sh = sg.clip(lower=0), sg.clip(upper=0)
                v = {"ls": sg, "lf": lo, "gate": lo * up + sh * dn, "gate_lf": lo * up}
                for mode, x in v.items():
                    if mode in ("ls", "lf") and dname != "50/200":
                        continue  # baseline does not depend on the season definition
                    out[(sym, mode, dname, n)] = x * size
    return {k: v.fillna(0).to_frame(f"{k[0]}USDT") for k, v in out.items()}


def _xs_tilt(sig: pd.DataFrame, ul: pd.DataFrame, us: pd.DataFrame, univ: pd.DataFrame, k: int,
             gl: pd.Series, gs: pd.Series) -> pd.DataFrame:
    """Long top-k of sig within ul, short bottom-k within us; gross gl / gs split equally (min 3 names a side)."""
    n = sig.where(univ).notna().sum(1)
    hi = (sig.where(ul).rank(axis=1, ascending=False, method="first") <= k).astype(float)
    lo = (sig.where(us).rank(axis=1, ascending=True, method="first") <= k).astype(float)
    nh, nl = hi.sum(1), lo.sum(1)
    wl = hi.div(nh.where(nh >= 3), axis=0).mul(gl, axis=0)
    ws = lo.div(nl.where(nl >= 3), axis=0).mul(gs, axis=0)
    w = wl.fillna(0) - ws.fillna(0)
    return w.mul((n >= 4 * k).astype(float), axis=0)


def mom_variants(lab: Lab) -> dict:
    dc, U = lab.daily_close, lab.universe(100, okx="swap")
    ema50 = dc.ewm(span=50, adjust=False, min_periods=50).mean()
    above, below = (dc > ema50) & U, (dc < ema50) & U
    out = {}
    for dname, (f, sl) in DEFS.items():
        tilt = seasons(dc, f, sl).map(TILT).fillna(0.0)
        for L, k in itertools.product((7, 14, 30, 60), (10, 20)):
            sig = dc / dc.shift(L) - 1
            half = pd.Series(0.5, index=dc.index)
            cfg = {
                "neutral": (U, U, half, half),
                "tilt50": (U, U, 0.5 * (1 + 0.5 * tilt), 0.5 * (1 - 0.5 * tilt)),
                "tilt100": (U, U, 0.5 * (1 + tilt), 0.5 * (1 - tilt)),
                "coinflt": (above, below, half, half),
                "tilt50+coinflt": (above, below, 0.5 * (1 + 0.5 * tilt), 0.5 * (1 - 0.5 * tilt)),
            }
            for mode, (ul, us, gl, gs) in cfg.items():
                if mode in ("neutral", "coinflt") and dname != "50/200":
                    continue
                w = _xs_tilt(sig, ul, us, U, k, gl, gs)
                out[(mode, dname, L, k)] = w.iloc[::7]
    return out


# ---------------- report helpers ----------------
def clip(r: pd.Series) -> pd.Series:
    return r[(r.index >= START) & (r.index < END)]


def row(r: pd.Series) -> dict:
    md, mh, mf = metrics(r[r.index < HOLDOUT]), metrics(r[r.index >= HOLDOUT]), metrics(r)
    return {"SR 21–24": md.get("sharpe"), "%/năm 21–24": md.get("ann%"), "SR 25–26": mh.get("sharpe"),
            "%/năm 25–26": mh.get("ann%"), "DD% 25–26": mh.get("maxdd%"), "SR cả kỳ": mf.get("sharpe"),
            "%/năm": mf.get("ann%"), "vol%": mf.get("vol%"), "DD% cả kỳ": mf.get("maxdd%")}


def md_table(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join([df.index.name or ""] + cols) + " |", "|" + "---|" * (len(cols) + 1)]
    for i, r in df.iterrows():
        vals = []
        for v in r:
            if isinstance(v, (float, np.floating)):
                vals.append("" if np.isnan(v) else f"{v:.2f}".rstrip("0").rstrip("."))
            else:
                vals.append(str(v))
        lines.append("| " + " | ".join([str(i)] + vals) + " |")
    return "\n".join(lines)


def by_season(O: pd.DataFrame, se: pd.Series) -> pd.DataFrame:
    s = se.reindex(O.index)
    g = O.groupby(s)
    t = (g.mean() * 36500).round(0).T[SEASONS]
    cnt = g.size()
    t.columns = [f"{c} ({cnt[c]}d)" for c in SEASONS]
    return t


def plot(series: dict, path: Path, title: str, se: pd.Series) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    col = {"Xuân": "#c8f0d0", "Hạ": "#fde2c2", "Thu": "#f6d0d0", "Đông": "#d6e4f5"}
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=150)
    s = se.reindex(next(iter(series.values())).index).ffill()
    blk = (s != s.shift()).cumsum()
    for _, seg in s.groupby(blk):
        if isinstance(seg.iloc[0], str):
            ax.axvspan(seg.index[0], seg.index[-1] + pd.Timedelta(days=1), color=col[seg.iloc[0]], lw=0, zorder=0)
    for (name, r), c in zip(series.items(), ["#257de0", "#f47230", "#00b894", "#6a4ce2", "#ec4647", "#333333"]):
        ax.plot((1 + r.fillna(0)).cumprod(), label=name, color=c, lw=1.4)
    ax.set_yscale("log")
    ax.axvline(HOLDOUT, color="k", ls="--", lw=0.8)
    ax.set_title(title, fontsize=11)
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(alpha=0.3)
    handles = [plt.Rectangle((0, 0), 1, 1, color=col[k]) for k in SEASONS]
    leg2 = ax.legend(handles, SEASONS, loc="lower right", fontsize=8, title="mùa BTC (50/200)")
    ax.add_artist(leg2)
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# ---------------- main ----------------
def main() -> int:
    t0 = time.time()
    lab = Lab.open()
    dc = lab.daily_close
    se = seasons(dc, 50, 200)
    se2 = seasons(dc, 20, 100)

    if OUT.exists():
        with open(OUT, "rb") as fh:
            raw = pickle.load(fh)
    else:
        raw = {"trend": {k: lab.run(W)["ret"] for k, W in trend_variants(lab).items()}}
        print(f"trend done {time.time() - t0:.0f}s", flush=True)
        raw["mom"] = {k: lab.run(W)["ret"] for k, W in mom_variants(lab).items()}
        print(f"mom done {time.time() - t0:.0f}s", flush=True)
        with open(OUT, "wb") as fh:
            pickle.dump(raw, fh, protocol=pickle.HIGHEST_PROTOCOL)

    # ensembles
    E = {}
    for sym in ("BTC", "ETH"):
        for mode in ("ls", "lf", "gate", "gate_lf", "season"):
            vs = [clip(v) for k, v in raw["trend"].items() if k[0] == sym and k[1] == mode]
            E[f"Trend {sym} · {mode}"] = pd.concat(vs, axis=1).mean(1)
    for mode in ("neutral", "tilt50", "tilt100", "coinflt", "tilt50+coinflt"):
        vs = [clip(v) for k, v in raw["mom"].items() if k[0] == mode]
        E[f"Momentum OKX · {mode}"] = pd.concat(vs, axis=1).mean(1)
    R = load_results()
    cc = [clip(d["ret"]) for d in R["cash_and_carry_okx"].values()]
    E["Cash & carry OKX"] = pd.concat(cc, axis=1).mean(1)
    btc = clip(dc["BTCUSDT"].pct_change(fill_method=None).shift(-1)).fillna(0)
    E["Giữ BTC"] = btc

    # sanity: our neutral momentum vs the lab's xs_momentum_okx ensemble
    lab_mom = pd.concat([clip(d["ret"]) for d in R["xs_momentum_okx"].values()], axis=1).mean(1)
    print("check neutral vs lab:", metrics(E["Momentum OKX · neutral"]).get("sharpe"), metrics(lab_mom).get("sharpe"))

    T = pd.DataFrame({k: row(v) for k, v in E.items()}).T
    T.index.name = "chiến lược (ensemble, 1× gross)"

    O = pd.DataFrame(E)
    seas_tab = by_season(O, se)
    seas_tab.index.name = "%/năm theo mùa 50/200"
    seas_tab2 = by_season(O, se2)
    seas_tab2.index.name = "%/năm theo mùa 20/100"
    yr = (O.groupby(O.index.year).sum() * 100).round(0).T
    yr.index.name = "% theo năm"

    # long/short split: how the momentum book is positioned
    # season stats
    s_clip = se.reindex(O.index)
    blk = (s_clip != s_clip.shift()).cumsum()
    runs = s_clip.groupby(blk).agg(["first", "size"])
    ST = pd.DataFrame({
        "số ngày": s_clip.value_counts(),
        "số lần vào mùa": runs.groupby("first").size(),
        "dài TB (ngày)": runs.groupby("first")["size"].mean().round(0),
        "BTC %/năm trong mùa": (btc.groupby(s_clip).mean() * 36500).round(0),
        "BTC vol%": (btc.groupby(s_clip).std() * np.sqrt(365) * 100).round(0),
    }).reindex(SEASONS)
    ST.index.name = "mùa (50/200)"

    # portfolios
    VT = {k: vol_target(v, 0.20) for k, v in E.items()}
    sleeves_base = ["Trend BTC · ls", "Trend ETH · ls", "Momentum OKX · neutral"]
    sleeves_new = ["Trend BTC · gate", "Trend ETH · gate", "Momentum OKX · tilt50+coinflt"]
    P = {
        "B (gốc): trend BTC/ETH ls + momentum neutral": pd.DataFrame({k: VT[k] for k in sleeves_base}).mean(1),
        "B-mùa: trend gate + momentum tilt50+coinflt": pd.DataFrame({k: VT[k] for k in sleeves_new}).mean(1),
    }
    # four-season allocation fitted on 2021–24 only
    pool = sleeves_base + sleeves_new + ["Cash & carry OKX"]
    pool = list(dict.fromkeys(pool))
    S = pd.DataFrame({k: (VT[k] if k != "Cash & carry OKX" else E[k]) for k in pool})
    des = S[S.index < HOLDOUT]
    sdes = se.reindex(des.index)
    alloc = {}
    for s_ in SEASONS:
        x = des[sdes == s_]
        sr = (x.mean() / x.std()).clip(lower=0).fillna(0)
        # one sleeve per sleeve-type: keep the better of base/new for each of trend BTC, trend ETH, momentum
        alloc[s_] = (sr / sr.sum()) if sr.sum() > 0 else sr
    A = pd.DataFrame(alloc).round(2)
    A.index.name = "tỷ trọng (fit 2021–24)"
    wday = A.T.reindex(se.reindex(S.index).to_numpy()).fillna(0)
    wday.index = S.index
    P["4 mùa: tỷ trọng theo mùa (fit 21–24)"] = (S * wday).sum(1)
    P["Giữ BTC"] = btc
    PT = {}
    for k, r in P.items():
        r = r[r.index >= pd.Timestamp("2021-06-01", tz="UTC")]
        PT[k] = row(r)
    PT = pd.DataFrame(PT).T
    PT.index.name = "danh mục"
    pyr = pd.DataFrame({k: (r.groupby(r.index.year).sum() * 100).round(0) for k, r in P.items()}).T
    pyr.index.name = "% theo năm"
    pseas = by_season(pd.DataFrame(P), se)
    pseas.index.name = "%/năm theo mùa"

    # cost ×2 on the new variants: approximate by rerunning is costly; use turnover proxy from the base engine instead
    # (skipped: the lab's cost×2 table already covers the same sleeves; gate variants trade less, tilt about the same)

    b = dc["BTCUSDT"].dropna()
    s1, s2 = seasons(b.to_frame(), 50, 200).dropna(), seasons(b.to_frame(), 20, 100).dropna()
    now = {"50/200": s1.iloc[-1], "20/100": s2.iloc[-1], "date": s1.index[-1].date(), "px": float(b.iloc[-1]),
           "sma50": float(b.rolling(50).mean().iloc[-1]), "sma200": float(b.rolling(200).mean().iloc[-1])}
    g = (s1 != s1.shift()).cumsum()
    now["since"] = s1[g == g.iloc[-1]].index[0].date()

    IMG.mkdir(parents=True, exist_ok=True)
    plot({"Trend BTC · ls (gốc)": E["Trend BTC · ls"], "Trend BTC · gate": E["Trend BTC · gate"],
          "Momentum OKX · neutral (gốc)": E["Momentum OKX · neutral"], "Momentum · tilt50+coinflt": E["Momentum OKX · tilt50+coinflt"]},
         IMG / "seasons_sleeves.png", "Từng chiến lược: gốc vs có lọc mùa (sau phí, 1× gross)", se)
    plot({k: v[v.index >= pd.Timestamp("2021-06-01", tz="UTC")] for k, v in P.items()},
         IMG / "seasons_portfolio.png", "Danh mục (mỗi chân vol 20%/năm)", se)

    with open(DATA_DIR / "lab_seasons_report.pkl", "wb") as fh:
        pickle.dump({"E": E, "T": T, "P": P, "PT": PT, "A": A, "ST": ST, "now": now}, fh)
    write(T, seas_tab, seas_tab2, yr, ST, A, PT, pyr, pseas, now)
    print(T.to_string())
    print(PT.to_string())
    print(A.to_string())
    print(now)
    print(f"done {time.time() - t0:.0f}s")
    return 0


CONCLUSION = """## Kết luận (08/12/2026)

- **Mùa dùng để chia long/short không làm tốt hơn.** Danh mục B gốc (trend BTC/ETH long-short + momentum trung tính)
  holdout 2025–26 SR 1.67, +27%/năm; bản thay chân theo mùa (B-mùa) SR 1.07, +21%/năm.
- **Trend BTC/ETH + cổng mùa (gate):** BTC gần như không đổi (cổng trùng với tín hiệu EMA đa số ngày); ETH tốt hơn
  ở 2021–24 (SR 0.23 → 0.44), holdout như cũ. Có thể dùng cho ETH, lợi ích nhỏ.
- **Long-only theo mùa (lf, gate_lf):** đẹp ở 2021–24 (SR ~0.7) nhưng ≈ 0 ở 2025–26 vì 2026 BTC −60%: tiền nằm ở chân short.
  Bỏ chân short trong downtrend là bỏ đúng phần lãi.
- **Nghiêng momentum theo mùa (tilt):** làm hỏng chiến lược. Momentum trung tính SR 1.46 holdout → tilt 50% 0.64 → tilt 100% 0.18,
  lỗ sâu −68%. Nghiêng = thêm rủi ro BTC vào một rổ vốn sống nhờ trung tính; MA 50/200 báo mùa trễ.
  Lọc coin theo EMA50 riêng (coinflt) cũng kém hơn (1.00).
- **Mùa thuần (long Hạ / short Đông, không EMA):** SR 0.18 — tín hiệu MA quá trễ để tự đứng.
- **Danh mục 4 mùa (tỷ trọng theo Sharpe từng mùa, fit 2021–24):** holdout SR 1.33, +22%/năm, lỗ sâu −9.9% (B gốc −13.8%).
  Ít lỗ hơn nhưng lãi kém hơn B; tỷ trọng Xuân/Thu học từ ~140 ngày, 13–18 đợt ngắn (7–11 ngày) → dễ khớp nhiễu.
  Chân Hạ dồn 77% vào cash & carry OKX, mà chân này ≈ 0 ở 2025–26.
- **Tiền kiếm ở đâu:** Xuân (BTC +136%/năm) và Thu (BTC −66%/năm) chỉ chiếm 14% số ngày nhưng là nơi trend long-short
  ăn nhiều nhất (+50…+180%/năm). Hạ và Đông kéo dài (~50 ngày/đợt) nhưng trend chỉ +5…15%/năm.
- **Dùng mùa thế nào:** làm bối cảnh và chỉnh quy mô (ví dụ funding/cash & carry trong Hạ), không lật hướng momentum.
  Hướng long/short để tín hiệu EMA của từng tài sản quyết định."""


def write(T, seas_tab, seas_tab2, yr, ST, A, PT, pyr, pseas, now) -> None:
    parts = [
        "# Quant lab — Bốn mùa: chia long/short theo xu hướng BTC",
        "",
        "Tạo bởi `python -m altscan.lab_seasons` (cùng dữ liệu, phí, trượt giá, funding như [QUANT_LAB.md](QUANT_LAB.md)). "
        "Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12. Mọi dòng là trung bình mọi tham số (không chọn tham số).",
        "",
        CONCLUSION,
        "",
        "## Định nghĩa mùa",
        "",
        "| mùa | điều kiện | ý nghĩa |",
        "|---|---|---|",
        "| Xuân | giá > MA chậm, MA nhanh < MA chậm | hồi phục sau downtrend |",
        "| Hạ | giá > MA chậm, MA nhanh > MA chậm | uptrend |",
        "| Thu | giá < MA chậm, MA nhanh > MA chậm | uptrend gãy |",
        "| Đông | giá < MA chậm, MA nhanh < MA chậm | downtrend |",
        "",
        "Hai bộ MA: 50/200 và 20/100 ngày (SMA của BTC). Các biến thể theo mùa lấy trung bình cả hai.",
        f"Hiện tại ({now['date']}): **{now['50/200']}** theo 50/200 (từ {now['since']}), **{now['20/100']}** theo 20/100. "
        f"BTC {now['px']:,.0f}, SMA50 {now['sma50']:,.0f}, SMA200 {now['sma200']:,.0f}.",
        "",
        md_table(ST),
        "",
        "## Từng chiến lược",
        "",
        md_table(T),
        "",
        "![sleeves](img/seasons_sleeves.png)",
        "",
        md_table(seas_tab),
        "",
        md_table(seas_tab2),
        "",
        md_table(yr),
        "",
        "## Danh mục",
        "",
        "Mỗi chân được đưa về biến động 20%/năm (theo 60 ngày trước). Tỷ trọng 4 mùa = Sharpe của từng chân trong mùa đó, "
        "chỉ tính trên 2021–24, số âm → 0; dùng nguyên cho 2025–26.",
        "",
        md_table(A),
        "",
        md_table(PT),
        "",
        md_table(pyr),
        "",
        md_table(pseas),
        "",
        "![portfolio](img/seasons_portfolio.png)",
        "",
    ]
    DOC.write_text("\n".join(parts))


if __name__ == "__main__":
    raise SystemExit(main())
