"""
Bốn mùa của BTC (live): mùa hiện tại, bối cảnh alt, việc nên làm, và bộ lọc long/short cho tín hiệu altscan.

    PYTHONPATH=. .venv/bin/python -m altscan.seasons            # in bản tin mùa (không gửi)
    PYTHONPATH=. .venv/bin/python -m altscan.seasons --send     # gửi Telegram

Mùa (nến ngày BTC đã đóng, SMA):
    Xuân  giá > SMA200, SMA50 < SMA200   hồi phục
    Hạ    giá > SMA200, SMA50 > SMA200   uptrend
    Thu   giá < SMA200, SMA50 > SMA200   uptrend gãy
    Đông  giá < SMA200, SMA50 < SMA200   downtrend
Mọi con số lịch sử bên dưới là 2021-03 → 2026-12, sau phí/trượt/funding (docs/QUANT_LAB_SEASONS.md,
docs/QUANT_LAB_ALTS.md, docs/ALTSCAN_SEASONS.md). HOT long = luật TP +20% / SL −10% / 72h trên ~4.000 lệnh giả lập;
short R = short HOT khi alt yếu (luật cũ TP10/SL5 24h — bản live có thêm L/S ≥ 2).
"""

from __future__ import annotations

import argparse
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from botdown.swing_common import h, now_vn

log = logging.getLogger("altscan")

SEASONS = ("Xuân", "Hạ", "Thu", "Đông")
ICON = {"Xuân": "🌱", "Hạ": "☀️", "Thu": "🍂", "Đông": "❄️"}
DESC = {
    "Xuân": "BTC vừa lấy lại SMA200, SMA50 còn dưới — hồi phục đầu chu kỳ",
    "Hạ": "BTC trên SMA200, SMA50 trên SMA200 — uptrend",
    "Thu": "BTC thủng SMA200, SMA50 còn trên — uptrend vừa gãy",
    "Đông": "BTC dưới SMA200, SMA50 dưới SMA200 — downtrend",
}
# Lịch sử theo mùa (50/200), %/năm trong các ngày thuộc mùa, hoặc %/lệnh.
HIST = {
    #        BTC  dài TB  trend BTC  momentum  rổ alt   HOT long  short R
    "Xuân": (136, 11, 174, 76, 216, -1.67, -0.03),
    "Hạ": (23, 51, 6, 24, -68, -0.79, 0.45),
    "Thu": (-66, 7, 85, 5, 52, -0.14, -0.93),
    "Đông": (10, 55, 15, 10, 3, -0.26, -0.21),
}
ADVICE = {
    "Xuân": [
        "Trend BTC/ETH: theo EMA ngày (thường đã lật sang long). Mùa trend lãi nhiều nhất (+174%/năm).",
        "Alt: rổ alt lớn có lịch sử tốt nhất mùa này (+216%/năm) → nếu muốn có alt thì giữ rổ 10–20 coin lớn, "
        "<b>không đuổi breakout</b>: long HOT mùa này −1.7%/lệnh.",
        "Short alt: tránh.",
    ],
    "Hạ": [
        "Trend BTC/ETH: giữ long theo EMA, không thêm đòn bẩy (trend chỉ +6%/năm trong mùa này).",
        "Alt: tiền chảy vào BTC, rổ alt −68%/năm → không ôm alt; long HOT −0.8%/lệnh.",
        "Short R (coin vừa bơm + đám đông long): mùa tốt nhất, +0.45%/lệnh cả 2021–24 lẫn 2025–26.",
    ],
    "Thu": [
        "Uptrend vừa gãy, mùa ngắn (~7 ngày), BTC −66%/năm: cắt long, để trend EMA lật sang short.",
        "Alt hay bật hồi mạnh (rổ alt +52%/năm) → không short alt đại trà; short R mùa này −0.9%/lệnh.",
        "Long HOT ≈ hoà (−0.1%/lệnh) — vẫn không có lợi thế.",
    ],
    "Đông": [
        "Trend BTC/ETH: short theo EMA; momentum chéo giữ trung tính (không nghiêng).",
        "Long alt chỉ khi funding alt âm (short đông → dễ squeeze); long HOT −0.26%/lệnh.",
        "Short R ≈ hoà (−0.2%/lệnh): chỉ lấy khi L/S ≥ 2.5.",
    ],
}
VOL_HI, VOL_LO = 58.0, 41.8     # BTC vol 30 ngày (%/năm): tercile 2021–2026
NEG_FUND = -2.0                  # funding alt trung vị (%/năm) dưới mức này = "âm" (bỏ nhiễu quanh 0)


@dataclass
class SeasonCtx:
    asof: str                       # ngày (UTC) của nến ngày BTC đóng gần nhất
    season: str                     # 50/200
    season_fast: str                # 20/100
    since: str                      # ngày bắt đầu mùa hiện tại (50/200)
    days_in: int
    btc: float
    sma50: float
    sma200: float
    btc_vol30: float                # %/năm
    trend: Dict[str, float] = field(default_factory=dict)       # BTC/ETH: TB dấu EMA 20/50/100/200 (−1…+1)
    breadth: float = float("nan")    # % top-50 alt trên EMA50 ngày
    alt_vs_btc30: float = float("nan")  # điểm %: trung vị alt 30d − BTC 30d
    fund_alt: float = float("nan")    # funding trung vị top-50 alt, %/năm
    mom_long: List[Tuple[str, float]] = field(default_factory=list)
    mom_short: List[Tuple[str, float]] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "SeasonCtx":
        d = json.loads(s)
        d["mom_long"] = [tuple(x) for x in d.get("mom_long", [])]
        d["mom_short"] = [tuple(x) for x in d.get("mom_short", [])]
        return cls(**d)


# ----------------------------------------------------------------------------- core math (offline-testable)
def season_of(close: pd.Series, fast: int = 50, slow: int = 200) -> pd.Series:
    """Season per daily close (NaN until the slow MA exists)."""
    mf, ms = close.rolling(fast).mean(), close.rolling(slow).mean()
    px_up, ma_up = close > ms, mf > ms
    s = np.where(px_up & ma_up, "Hạ", np.where(px_up, "Xuân", np.where(ma_up, "Thu", "Đông")))
    return pd.Series(s, index=close.index).where(ms.notna())


def trend_vote(close: pd.Series) -> float:
    """Mean sign of close vs EMA 20/50/100/200 on the last bar (lab ensemble: +1 all long, −1 all short)."""
    v = []
    for n in (20, 50, 100, 200):
        if len(close) >= n:
            e = close.ewm(span=n, adjust=False).mean().iloc[-1]
            v.append(float(np.sign(close.iloc[-1] - e)))
    return float(np.mean(v)) if v else float("nan")


def build_ctx(btc: pd.Series, eth: Optional[pd.Series], alts: Dict[str, pd.Series],
              fund_alt_ann: float = float("nan"), mom_k: int = 5) -> SeasonCtx:
    """btc/eth/alts: daily closes of CLOSED bars, indexed by day."""
    s1, s2 = season_of(btc).dropna(), season_of(btc, 20, 100).dropna()
    g = (s1 != s1.shift()).cumsum()
    since = s1[g == g.iloc[-1]].index[0]
    rv = float(np.log(btc).diff().tail(30).std() * np.sqrt(365) * 100)
    trend = {"BTC": trend_vote(btc)}
    if eth is not None and len(eth):
        trend["ETH"] = trend_vote(eth)
    above, r30 = [], {}
    for sym, c in alts.items():
        if len(c) >= 50:
            above.append(c.iloc[-1] > c.ewm(span=50, adjust=False).mean().iloc[-1])
        if len(c) > 30:
            r30[sym] = c.iloc[-1] / c.iloc[-31] - 1
    btc30 = btc.iloc[-1] / btc.iloc[-31] - 1
    rs = pd.Series(r30, dtype=float).sort_values(ascending=False)
    return SeasonCtx(
        asof=str(pd.Timestamp(btc.index[-1]).date()), season=s1.iloc[-1], season_fast=s2.iloc[-1],
        since=str(pd.Timestamp(since).date()), days_in=int((btc.index[-1] - since).days) + 1,
        btc=float(btc.iloc[-1]), sma50=float(btc.tail(50).mean()), sma200=float(btc.tail(200).mean()),
        btc_vol30=rv, trend=trend,
        breadth=float(np.mean(above) * 100) if above else float("nan"),
        alt_vs_btc30=float((rs.median() - btc30) * 100) if len(rs) else float("nan"),
        fund_alt=float(fund_alt_ann),
        mom_long=[(k, round(float(v) * 100, 1)) for k, v in rs.head(mom_k).items()],
        mom_short=[(k, round(float(v) * 100, 1)) for k, v in rs.tail(mom_k).iloc[::-1].items()],
    )


# ----------------------------------------------------------------------------- filter
def allowed(ctx: Optional[SeasonCtx], side: int, cfg) -> bool:
    """True if a long (side 1) / short (side −1) altscan signal may be alerted in this season."""
    if ctx is None or getattr(cfg, "season_filter", "off") != "block":
        return True
    ok = cfg.season_long_allow if side > 0 else cfg.season_short_allow
    if ctx.season in ok:
        return True
    # exceptions backed by the alt study: crowded shorts (funding alt < 0) → long alt allowed
    if side > 0 and cfg.season_long_if_neg_funding and np.isfinite(ctx.fund_alt) and ctx.fund_alt < NEG_FUND:
        return True
    return False


def overlays(ctx: SeasonCtx) -> List[str]:
    out = []
    if np.isfinite(ctx.btc_vol30) and ctx.btc_vol30 > VOL_HI:
        out.append(f"⚡ Vol BTC cao ({ctx.btc_vol30:.0f}%/năm): giảm ~50% quy mô trend và momentum "
                   "(cả hai lỗ khi vol cao: −25%/−55%/năm).")
    if np.isfinite(ctx.breadth) and ctx.breadth < 20:
        out.append(f"📉 Chỉ {ctx.breadth:.0f}% alt trên EMA50: alt quá bán; momentum chéo yếu ở vùng này.")
    elif np.isfinite(ctx.breadth) and ctx.breadth > 80:
        out.append(f"📈 {ctx.breadth:.0f}% alt trên EMA50: thị trường alt nóng.")
    if np.isfinite(ctx.fund_alt):
        if ctx.fund_alt < NEG_FUND:
            out.append(f"🧲 Funding alt âm ({ctx.fund_alt:.0f}%/năm): phe short đông → long rổ alt có lợi thế "
                       "(+149%/năm lịch sử), tránh short alt.")
        elif ctx.fund_alt > 30:
            out.append(f"🔥 Funding alt nóng ({ctx.fund_alt:.0f}%/năm): momentum chéo chạy tốt, long alt rủi ro.")
    if np.isfinite(ctx.alt_vs_btc30) and ctx.alt_vs_btc30 > 5:
        out.append(f"🚫 Alt vừa mạnh hơn BTC {ctx.alt_vs_btc30:+.0f} điểm/30 ngày: đừng đuổi altseason "
                   "(sau đó rổ alt −56%/năm).")
    return out


def _trend_word(v: float) -> str:
    if not np.isfinite(v):
        return "n/a"
    if v >= 0.75:
        return f"LONG ({v:+.0%})"
    if v <= -0.75:
        return f"SHORT ({v:+.0%})"
    return f"lẫn ({v:+.0%})"


def filter_line(ctx: SeasonCtx, cfg) -> str:
    if getattr(cfg, "season_filter", "off") == "off":
        return "Bộ lọc mùa: tắt"
    lo = "✅" if allowed(ctx, 1, cfg) else "⛔"
    sh = "✅" if allowed(ctx, -1, cfg) else "⛔"
    mode = "chặn" if cfg.season_filter == "block" else "chỉ gắn nhãn"
    return f"Bộ lọc mùa ({mode}): long alt {lo} · short alt {sh}"


def format_season(ctx: SeasonCtx, cfg, title: str = "Mùa thị trường") -> str:
    s = ctx.season
    b, d, tr, mo, alt, hl, rs = HIST[s]
    lines = [
        f"{ICON[s]} <b>{h(title)}: {s.upper()}</b> · {now_vn():%d/%m %H:%M} VN",
        f"{h(DESC[s])}. Từ {ctx.since} ({ctx.days_in} ngày; mùa này dài TB ~{d} ngày). "
        f"Bộ nhanh 20/100: {h(ctx.season_fast)}.",
        f"BTC <code>{ctx.btc:,.0f}</code> · SMA50 {ctx.sma50:,.0f} · SMA200 {ctx.sma200:,.0f} · vol 30d {ctx.btc_vol30:.0f}%",
        f"Trend EMA: BTC {_trend_word(ctx.trend.get('BTC', float('nan')))} · ETH {_trend_word(ctx.trend.get('ETH', float('nan')))}",
        f"Alt: {ctx.breadth:.0f}% trên EMA50 · alt−BTC 30d {ctx.alt_vs_btc30:+.0f} điểm · funding alt {ctx.fund_alt:.0f}%/năm",
        "",
        "<b>Nên làm</b>",
    ]
    lines += [f"• {x}" for x in ADVICE[s]]
    ov = overlays(ctx)
    if ov:
        lines += ["", "<b>Lưu ý hôm nay</b>"] + [f"• {h(x)}" for x in ov]
    if ctx.mom_long:
        lines += ["", "<b>Momentum 30 ngày</b> (top 100 volume, coin có trên OKX; long mạnh / short yếu, đổi tuần)",
                  "Mạnh: " + ", ".join(f"{h(k.replace('USDT', ''))} {v:+.0f}%" for k, v in ctx.mom_long),
                  "Yếu: " + ", ".join(f"{h(k.replace('USDT', ''))} {v:+.0f}%" for k, v in ctx.mom_short)]
    lines += ["", f"<b>{h(filter_line(ctx, cfg))}</b>",
              f"Lịch sử mùa {s}: BTC {b:+d}%/năm · trend BTC {tr:+d}% · momentum {mo:+d}% · rổ alt {alt:+d}% · "
              f"long HOT {hl:+.2f}%/lệnh · short R {rs:+.2f}%/lệnh",
              "<i>Thống kê 2021–2026 sau phí; không phải lời khuyên đầu tư.</i>"]
    return "\n".join(lines)


def season_tag(ctx: Optional[SeasonCtx], side: int) -> str:
    """One line for a HOT/R alert."""
    if ctx is None:
        return ""
    s = ctx.season
    hist = HIST[s][5] if side > 0 else HIST[s][6]
    what = "long HOT" if side > 0 else "short R"
    warn = "⚠️ " if hist < 0 else ""
    return f"{ICON[s]} Mùa {s} BTC · {warn}{what} lịch sử mùa này {hist:+.2f}%/lệnh"


# ----------------------------------------------------------------------------- live fetch
def _daily(client, sym: str, limit: int) -> pd.Series:
    df = client.klines(sym, "1d", limit)
    if df is None or df.empty:
        return pd.Series(dtype=float)
    df = df[df["close_time"] <= pd.Timestamp.now(tz="UTC")] if "close_time" in df else df.iloc[:-1]
    return pd.Series(df["close"].astype(float).to_numpy(), index=pd.DatetimeIndex(df["open_time"]))


def _base(sym: str) -> str:
    import re
    return re.sub(r"^(1000000|10000|1000|1M)", "", sym[:-4])


def _okx_bases() -> set:
    """Bases with an OKX USDT swap (data/altscan/okx_instruments.json); empty set if the file is missing."""
    from altscan.config import DATA_DIR
    p = DATA_DIR / "okx_instruments.json"
    try:
        return set(json.loads(p.read_text())["swap"])
    except Exception:  # noqa: BLE001
        return set()


def fetch(client, table: Optional[pd.DataFrame] = None, n_alts: int = 50, n_mom: int = 100) -> SeasonCtx:
    """BTC/ETH 260 closed daily bars + top-n alts by 24h volume (from the scan table) → SeasonCtx."""
    btc = _daily(client, "BTCUSDT", 260)
    eth = _daily(client, "ETHUSDT", 260)
    alts: Dict[str, pd.Series] = {}
    fund = float("nan")
    if table is not None and len(table):
        t = table[table["tier"] != "small"] if "tier" in table else table
        t = t.sort_values("qv24", ascending=False)
        okx = _okx_bases()
        if okx:   # same universe as the lab: coins OKX lists as USDT swaps
            t = t[[_base(s) in okx for s in t.index]]
        syms = list(t.index[:n_mom])
        with ThreadPoolExecutor(6) as ex:
            for sym, c in zip(syms, ex.map(lambda s: _daily(client, s, 80), syms)):
                if len(c) >= 31:   # ≥ 30 days of history (lab min age)
                    alts[sym] = c
        f = t["funding"].head(n_alts).astype(float)          # decimal rate per 8h funding interval
        fund = float(f.median() * 3 * 365 * 100) if f.notna().any() else float("nan")
    ctx = build_ctx(btc, eth, {k: alts[k] for k in list(alts)[:n_alts]}, fund)
    if len(alts) > n_alts:  # momentum list on the wider universe
        full = build_ctx(btc, None, alts, fund)
        ctx.mom_long, ctx.mom_short = full.mom_long, full.mom_short
    return ctx


class SeasonCache:
    """Refresh once per UTC day (after the daily close); keep the last good value on errors."""

    def __init__(self):
        self.ctx: Optional[SeasonCtx] = None
        self.day: Optional[str] = None

    def get(self, client, table, now: pd.Timestamp, store=None) -> Optional[SeasonCtx]:
        day = f"{pd.Timestamp(now).tz_convert('UTC'):%Y-%m-%d}"
        if self.ctx is None and store is not None and store.get("season_ctx"):
            try:
                self.ctx = SeasonCtx.from_json(store.get("season_ctx"))
                self.day = store.get("season_day")
            except Exception:  # noqa: BLE001
                self.ctx = None
        if self.day != day:
            try:
                self.ctx = fetch(client, table)
                self.day = day
                if store is not None:
                    store.set("season_ctx", self.ctx.to_json())
                    store.set("season_day", day)
            except Exception as e:  # noqa: BLE001 — never block the scanner
                log.warning("season refresh failed: %s", e)
        return self.ctx


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--send", action="store_true")
    a = ap.parse_args(argv)
    from altscan.config import CFG
    from altscan.scan import UniverseCache, run_scan
    from data_loaders.binance_futures import BinanceFutures
    c = BinanceFutures()
    res = run_scan(c, CFG, UniverseCache(), None)
    ctx = fetch(c, res.table)
    msg = format_season(ctx, CFG)
    print(msg)
    if a.send:
        from notify.telegram import send_message
        print(send_message(msg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
