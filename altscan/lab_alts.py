"""
Quant lab — futures on altcoins only, and an altcoin index: what works and WHEN it pays.

    PYTHONPATH=. .venv/bin/python -m altscan.lab_alts            # → docs/QUANT_LAB_ALTS.md

Alt index = equal weight of the top-N alts by 30-day volume (BTC, ETH excluded), perps, rebalanced weekly.
Index level for signals is built from daily closes known at 00:00 UTC (no look-ahead).

Strategies (1× gross, same fees/slippage/funding as altscan.lab_engine; each line = mean over its parameters):
  hold            long the index (perp, pays funding)
  idx_trend ls/lf index above EMA n → long the basket, below → short (ls) / flat (lf); n = 20/50/100/200
  idx_trend+mùa   lf, only while BTC season is Xuân/Hạ (altscan.lab_seasons, 50/200 and 20/100)
  ratio           long the basket only while alt-index/BTC is above its MA n (alt season), else flat
  idx+ratio       long when index trend AND ratio trend are up, short when both down, else flat
  coin_trend      each alt on its own: above its EMA n → long, below → short (ls) / flat (lf), equal weight
  alt−BTC         long the alt index, short the same $ of BTC (static spread)
  xs_mom_alt      cross-sectional momentum inside the alt universe (long top-k / short bottom-k, weekly)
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
from altscan.lab_seasons import SEASONS, UP, seasons
from altscan.lab_strats import ALT_EXCL, _xs_ls

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "QUANT_LAB_ALTS.md"
IMG = ROOT / "docs" / "img"
OUT = DATA_DIR / "lab_alts.pkl"
START, END = pd.Timestamp("2021-03-01", tz="UTC"), pd.Timestamp("2026-12-06", tz="UTC")
HOLDOUT = pd.Timestamp("2025-01-01", tz="UTC")
EMAS = (20, 50, 100, 200)


# ---------------- index ----------------
def alt_universe(lab: Lab, n: int, okx: str | None = None) -> pd.DataFrame:
    U = lab.universe(n + 2, okx=okx)
    U[list(ALT_EXCL & set(U.columns))] = False
    return U


def index_level(lab: Lab, U: pd.DataFrame) -> pd.Series:
    """Equal-weight index of the universe, level at each 00:00 using closes up to then."""
    dc = lab.daily_close
    r = (dc / dc.shift(1) - 1).clip(-0.9, 3.0)
    ir = r.where(U.shift(1, fill_value=False)).mean(1).fillna(0)
    return (1 + ir).cumprod()


def basket(U: pd.DataFrame, sign: pd.Series) -> pd.DataFrame:
    n = U.sum(1).replace(0, np.nan)
    return U.astype(float).div(n, axis=0).mul(sign, axis=0).fillna(0)


def weekly(W: pd.DataFrame) -> pd.DataFrame:
    return W.iloc[::7]


# ---------------- strategies ----------------
def build(lab: Lab) -> dict:
    dc = lab.daily_close
    btc = dc["BTCUSDT"]
    se = {d: seasons(dc, f, s) for d, (f, s) in {"50/200": (50, 200), "20/100": (20, 100)}.items()}
    out = {}
    for uni, (n, okx) in {"top50": (50, None), "top20": (20, None), "top50 OKX": (50, "swap")}.items():
        U = alt_universe(lab, n, okx)
        lvl = index_level(lab, U)
        ratio = lvl / (btc / btc.dropna().iloc[0])
        one = pd.Series(1.0, index=dc.index)
        out[(uni, "hold", "")] = weekly(basket(U, one))
        out[(uni, "alt−BTC", "")] = weekly(basket(U, one).assign(BTCUSDT=-1.0))
        for m in EMAS:
            ema = lvl.ewm(span=m, adjust=False, min_periods=m).mean()
            sg = np.sign(lvl - ema).where(ema.notna(), 0)
            out[(uni, "idx_trend ls", m)] = basket(U, sg)
            out[(uni, "idx_trend lf", m)] = basket(U, sg.clip(lower=0))
            for d, s in se.items():
                out[(uni, "idx_trend lf+mùa", f"{m} {d}")] = basket(U, sg.clip(lower=0) * s.isin(UP))
            rma = ratio.rolling(m).mean()
            rs = np.sign(ratio - rma).where(rma.notna(), 0)
            out[(uni, "ratio lf", m)] = basket(U, rs.clip(lower=0))
            both = ((sg > 0) & (rs > 0)).astype(float) - ((sg < 0) & (rs < 0)).astype(float)
            out[(uni, "idx+ratio ls", m)] = basket(U, both)
            if uni != "top20":
                ce = dc.ewm(span=m, adjust=False, min_periods=m).mean()
                cs = np.sign(dc - ce).where(U).fillna(0)
                nU = U.sum(1).replace(0, np.nan)
                out[(uni, "coin_trend ls", m)] = cs.div(nU, axis=0).fillna(0)
                out[(uni, "coin_trend lf", m)] = cs.clip(lower=0).div(nU, axis=0).fillna(0)
        if uni != "top20":
            U100 = alt_universe(lab, 100, okx)
            for L, k in itertools.product((7, 14, 30, 60), (10, 20)):
                out[(uni, "xs_mom_alt", f"L{L} k{k}")] = weekly(_xs_ls(dc / dc.shift(L) - 1, U100, k))
    return out


# ---------------- context (all known at 00:00 of the day) ----------------
def context(lab: Lab) -> pd.DataFrame:
    dc = lab.daily_close
    U = alt_universe(lab, 50)
    lvl = index_level(lab, U)
    btc = dc["BTCUSDT"]
    ratio = lvl / btc
    r30 = dc / dc.shift(30) - 1
    spread = r30.where(U).median(1) - r30["BTCUSDT"]
    ema50 = dc.ewm(span=50, adjust=False, min_periods=50).mean()
    breadth = ((dc > ema50) & U).sum(1) / U.sum(1).replace(0, np.nan)
    f = lab.M["fund"].resample("1D").sum()
    f.index = f.index + pd.Timedelta(days=1)
    fund7 = f.reindex(dc.index).where(U).median(1).rolling(7).mean() * 365 * 100  # %/year, alts median
    rv = np.log(btc).diff().rolling(30).std() * np.sqrt(365)
    idx_ret = lvl.shift(-1) / lvl - 1  # index return of the day starting at this 00:00

    def terc(x, lo, hi, labels):
        q1, q2 = x.expanding(180).quantile(0.33), x.expanding(180).quantile(0.67)
        return pd.Series(np.where(x.isna() | q1.isna(), None, np.where(x < q1, labels[0], np.where(x > q2, labels[2], labels[1]))), index=x.index)

    C = pd.DataFrame(index=dc.index)
    C["Mùa BTC"] = seasons(dc, 50, 200)
    C["Alt vs BTC 30d"] = np.where(spread > 0.05, "Alt mạnh hơn", np.where(spread < -0.10, "Alt yếu hơn", "Ngang BTC"))
    C["Breadth (alt trên EMA50)"] = pd.cut(breadth, [-0.01, 0.2, 0.4, 0.6, 0.8, 1.01], labels=["<20%", "20–40%", "40–60%", "60–80%", ">80%"]).astype(object)
    C["Funding alt 7d"] = pd.cut(fund7, [-1e9, 0, 10, 30, 1e9], labels=["âm", "0–10%/năm", "10–30%/năm", ">30%/năm"]).astype(object)
    C["Vol BTC"] = terc(rv, 0, 0, ["thấp", "vừa", "cao"])
    C["Tỉ số alt/BTC vs MA50"] = np.where(ratio > ratio.rolling(50).mean(), "trên MA50", "dưới MA50")
    C["_idx_ret"] = idx_ret
    C["_breadth"] = breadth
    C["_fund7"] = fund7
    C["_lvl"] = lvl
    C["_ratio"] = ratio
    return C


# ---------------- report ----------------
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


ORDER = {"Mùa BTC": SEASONS, "Breadth (alt trên EMA50)": ["<20%", "20–40%", "40–60%", "60–80%", ">80%"],
         "Funding alt 7d": ["âm", "0–10%/năm", "10–30%/năm", ">30%/năm"], "Vol BTC": ["thấp", "vừa", "cao"],
         "Alt vs BTC 30d": ["Alt mạnh hơn", "Ngang BTC", "Alt yếu hơn"], "Tỉ số alt/BTC vs MA50": ["trên MA50", "dưới MA50"]}


def by_ctx(O: pd.DataFrame, lab_: pd.Series, order) -> pd.DataFrame:
    g = O.groupby(lab_.reindex(O.index))
    t = (g.mean() * 36500).round(0).T
    cnt = g.size()
    cols = [c for c in order if c in t.columns]
    t = t[cols]
    t.columns = [f"{c} ({cnt[c]}d)" for c in cols]
    return t


def forward(C: pd.DataFrame, key: str, h: int, order) -> pd.DataFrame:
    """Alt-index forward h-day return by context at the start (non-overlapping starts every h days)."""
    lvl = C["_lvl"]
    fr = (lvl.shift(-h - 1) / lvl.shift(-1) - 1)  # level at 00:00 of day+1 is the close of the start day
    d = pd.DataFrame({"k": C[key], "fr": fr}).dropna()
    d = d[(d.index >= START) & (d.index < END)].iloc[::h]
    g = d.groupby("k")["fr"]
    t = pd.DataFrame({"số mẫu": g.size(), f"TB {h}d %": (g.mean() * 100).round(1), f"trung vị {h}d %": (g.median() * 100).round(1),
                      "% lần dương": (g.apply(lambda x: (x > 0).mean()) * 100).round(0)})
    return t.reindex([o for o in order if o in t.index])


def plot(C: pd.DataFrame, E: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 7), dpi=150, sharex=True, gridspec_kw={"height_ratios": [3, 1.2]})
    for (name, r), c in zip(E.items(), ["#6a4ce2", "#f47230", "#257de0", "#00b894", "#ec4647", "#333333"]):
        a1.plot((1 + r.fillna(0)).cumprod(), label=name, color=c, lw=1.3)
    a1.set_yscale("log")
    a1.axvline(HOLDOUT, color="k", ls="--", lw=0.8)
    a1.legend(fontsize=8, loc="upper left")
    a1.grid(alpha=0.3)
    a1.set_title("Futures chỉ altcoin (sau phí/trượt/funding, 1× gross)", fontsize=11)
    b = clip(C["_breadth"])
    a2.fill_between(b.index, 0, b * 100, color="#257de0", alpha=0.35, lw=0)
    a2.axhline(60, color="#00b894", lw=0.8, ls="--")
    a2.axhline(20, color="#ec4647", lw=0.8, ls="--")
    a2.set_ylabel("% alt trên EMA50")
    a2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


NAMES = {
    "hold": "Long chỉ số alt (giữ)", "alt−BTC": "Long alt / short BTC", "idx_trend ls": "Trend chỉ số alt long-short",
    "idx_trend lf": "Trend chỉ số alt long/flat", "idx_trend lf+mùa": "Trend chỉ số alt long/flat + BTC Xuân/Hạ",
    "ratio lf": "Long alt khi alt/BTC trên MA (altseason)", "idx+ratio ls": "Trend chỉ số + tỉ số alt/BTC (cùng chiều)",
    "coin_trend ls": "Trend từng coin alt long-short", "coin_trend lf": "Trend từng coin alt long/flat",
    "xs_mom_alt": "Momentum chéo chỉ alt (trung tính)",
}


def main() -> int:
    t0 = time.time()
    lab = Lab.open()
    if OUT.exists():
        with open(OUT, "rb") as fh:
            raw = pickle.load(fh)
    else:
        raw = {k: lab.run(W) for k, W in build(lab).items()}
        with open(OUT, "wb") as fh:
            pickle.dump(raw, fh, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"backtests {time.time() - t0:.0f}s", flush=True)
    C = context(lab)

    E, DEC = {}, {}
    for uni in ("top50", "top20", "top50 OKX"):
        for strat in NAMES:
            ks = [k for k in raw if k[0] == uni and k[1] == strat]
            if not ks:
                continue
            name = f"{NAMES[strat]} · {uni}"
            E[name] = pd.concat([clip(raw[k]["ret"]) for k in ks], axis=1).mean(1)
            L = sum(clip(raw[k]) for k in ks) / len(ks)
            DEC[name] = {"giá": L.gross.mean() * 36500, "funding": L.fund.mean() * 36500, "phí+trượt": L.cost.mean() * 36500,
                         "long TB": L.long.mean(), "short TB": L.short.mean()}
    btc = clip(lab.daily_close["BTCUSDT"].pct_change(fill_method=None).shift(-1)).fillna(0)
    E["Giữ BTC"] = btc

    T = pd.DataFrame({k: row(v) for k, v in E.items()}).T
    T.index.name = "chiến lược (TB mọi tham số)"
    D = pd.DataFrame(DEC).T.round(2)
    D.index.name = "%/năm ở 1× gross"

    main_keys = [f"{NAMES[s]} · top50" for s in NAMES] + ["Giữ BTC"]
    O = pd.DataFrame({k: E[k] for k in main_keys})
    CT = {k: by_ctx(O, C[k], ORDER[k]) for k in ORDER}
    for t in CT.values():
        t.index.name = "%/năm"
    yr = (O.groupby(O.index.year).sum() * 100).round(0).T
    yr.index.name = "% theo năm"
    FW = {k: forward(C, k, 30, ORDER[k]) for k in ("Mùa BTC", "Breadth (alt trên EMA50)", "Funding alt 7d", "Tỉ số alt/BTC vs MA50", "Alt vs BTC 30d")}

    # two-way: BTC season × breadth for holding the index
    hold = E["Long chỉ số alt (giữ) · top50"]
    tw = pd.DataFrame({"r": hold, "s": C["Mùa BTC"].reindex(hold.index), "b": C["Breadth (alt trên EMA50)"].reindex(hold.index)}).dropna()
    TW = (tw.groupby(["s", "b"])["r"].mean() * 36500).round(0).unstack().reindex(index=SEASONS, columns=ORDER["Breadth (alt trên EMA50)"])
    TWn = tw.groupby(["s", "b"]).size().unstack().reindex(index=SEASONS, columns=ORDER["Breadth (alt trên EMA50)"])
    TWs = TW.astype("Int64").astype(str) + " (" + TWn.fillna(0).astype(int).astype(str) + "d)"
    TWs.index.name = "giữ alt %/năm: mùa × breadth"

    # portfolio: add the best alt sleeve to portfolio B
    rep = DATA_DIR / "lab_oos.pkl"
    PT = None
    if rep.exists():
        with open(rep, "rb") as fh:
            lab_oos = pickle.load(fh)
        Bp = lab_oos["P"]["B: trend BTC + trend ETH + momentum OKX"]
        best = T.loc[[k for k in T.index if "top50 OKX" in k]].sort_values("SR 21–24", ascending=False).index[0]
        P = {"B gốc": Bp, f"B + {best} (vol 20%)": (3 * Bp + vol_target(E[best], 0.20).reindex(Bp.index).fillna(0)) / 4}
        PT = pd.DataFrame({k: row(v[v.index >= pd.Timestamp("2021-06-01", tz="UTC")]) for k, v in P.items()}).T
        PT.index.name = "danh mục (chân alt chọn theo SR 21–24)"

    now = C.drop(columns=["_idx_ret", "_lvl", "_ratio"]).dropna(subset=["Mùa BTC"]).iloc[-1]
    IMG.mkdir(parents=True, exist_ok=True)
    plot(C, {k: E[k] for k in ("Long chỉ số alt (giữ) · top50", "Trend chỉ số alt long-short · top50", "Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50",
                               "Momentum chéo chỉ alt (trung tính) · top50 OKX", "Long alt / short BTC · top50", "Giữ BTC")}, IMG / "alts_equity.png")

    write(T, D, CT, yr, FW, TWs, PT, now)
    pd.set_option("display.width", 250)
    print(T.to_string())
    print(D.to_string())
    for k, t in CT.items():
        print(k); print(t.to_string())
    print(yr.to_string())
    for k, t in FW.items():
        print(k); print(t.to_string())
    print(TWs.to_string())
    if PT is not None:
        print(PT.to_string())
    print(now)
    print(f"done {time.time() - t0:.0f}s")
    return 0


CONCLUSION = """## Kết luận (08/12/2026)

- **Long chỉ số alt bằng futures và giữ: thua cả chu kỳ.** Top 50 alt đều nhau: −8%/năm, lỗ sâu −97% (2022 và 2025 mỗi năm
  mất gần hết). Thắng BTC chỉ ở 2021 và 2023. Long alt/short BTC cũng âm (−14%/năm): alt yếu hơn BTC kéo dài từ 2022.
- **Giữ alt chỉ đáng khi BTC vào mùa Xuân** (giá vừa vượt SMA200, SMA50 còn dưới): +216%/năm trong 142 ngày (13 đợt).
  Trong mùa Hạ (BTC uptrend) chỉ số alt **−68%/năm**: tiền chảy vào BTC, không xuống alt.
- **Đuổi "altseason" thua:** long alt khi tỉ số alt/BTC trên MA → −9%/năm, holdout SR −1.35. Khi alt vừa mạnh hơn BTC 30 ngày,
  chỉ số alt sau đó −56%/năm; khi alt vừa yếu hơn → +43%/năm. Sức mạnh alt hồi quy, không kéo dài.
- **Trend trên chỉ số alt:** long-short gần hoà (SR 0.14). Short alt lãi về giá (+35%/năm) nhưng trả funding −19%/năm.
  Long/flat âm ở holdout. Trend từng coin alt cũng ≈ 0.
- **Thứ duy nhất có lợi thế với futures alt: momentum chéo trung tính** (long 10–20 alt mạnh nhất, short yếu nhất, đổi tuần).
  Coin có trên OKX: SR 0.90 cả kỳ, holdout 1.42, +44%/năm, lỗ sâu −23%. Tốt khi breadth 20–80%, vol BTC vừa, funding alt > 30%/năm;
  lỗ khi vol BTC cao (−55%/năm) và breadth < 20%. Phần lớn trùng chân momentum đã có trong danh mục B
  (thêm vào B: holdout SR 1.61 → 1.79, nhưng 2021–24 0.74 → 0.67) → không cần chân riêng.
- **Funding là tín hiệu nhiệt:** funding alt âm (short đông) → chỉ số alt +149%/năm (short squeeze); 0–10%/năm (bình thường) → −53%.
- Cẩn trọng: bảng theo bối cảnh là trung bình ngày; Xuân/Thu ít đợt. Lợi nhuận 30 ngày tới theo bối cảnh
  (mẫu không chồng nhau) không cho tín hiệu nào chắc chắn (≤ 34 mẫu mỗi ô)."""


def write(T, D, CT, yr, FW, TWs, PT, now) -> None:
    parts = [
        "# Quant lab — Futures chỉ altcoin và chỉ số altcoin",
        "",
        "Tạo bởi `python -m altscan.lab_alts` (dữ liệu, phí, trượt giá, funding như [QUANT_LAB.md](QUANT_LAB.md); mùa BTC như "
        "[QUANT_LAB_SEASONS.md](QUANT_LAB_SEASONS.md)). Chỉ số alt = trung bình đều top 50 alt theo volume 30 ngày (bỏ BTC/ETH), "
        "perp, cân lại mỗi tuần; gồm cả coin đã bị gỡ. Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12.",
        "",
        CONCLUSION,
        "",
        f"Bối cảnh hiện tại ({now.name.date()}): mùa BTC **{now['Mùa BTC']}**, breadth {now['_breadth']:.0%} alt trên EMA50, "
        f"funding alt 7 ngày {now['_fund7']:.1f}%/năm, alt vs BTC 30 ngày: {now['Alt vs BTC 30d']}, tỉ số alt/BTC {now['Tỉ số alt/BTC vs MA50']}.",
        "",
        "## Từng chiến lược",
        "",
        md_table(T),
        "",
        "![alts](img/alts_equity.png)",
        "",
        "### Lãi đến từ đâu",
        "",
        md_table(D),
        "",
        "## Khi nào có lãi (top 50, %/năm trung bình trong các ngày thuộc bối cảnh)",
        "",
    ]
    for k, t in CT.items():
        parts += [f"### {k}", "", md_table(t), ""]
    parts += ["### Mùa × breadth (giữ chỉ số alt)", "", md_table(TWs), "",
              "### Lợi nhuận 30 ngày tới của chỉ số alt theo bối cảnh lúc vào (mẫu không chồng nhau)", ""]
    for k, t in FW.items():
        t = t.copy()
        t.index.name = k
        parts += [md_table(t), ""]
    parts += ["## Theo năm", "", md_table(yr), ""]
    if PT is not None:
        parts += ["## Thêm vào danh mục B", "", md_table(PT), ""]
    DOC.write_text("\n".join(parts))


if __name__ == "__main__":
    raise SystemExit(main())
