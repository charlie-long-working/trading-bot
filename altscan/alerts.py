"""Telegram HTML messages for altscan (all dynamic text escaped with swing_common.h)."""

from __future__ import annotations

import math
from collections import Counter
from typing import Dict, List, Optional

import pandas as pd

from altscan.score import KIND_LABEL
from altscan.store import stats
from botdown.swing_common import h, now_vn

FOOTER = "<i>Chỉ là bộ lọc để tự xem chart — không phải lời khuyên đầu tư.</i>"
KIND_ICON = {"B": "🔥", "F": "⏱", "R": "🔻", "D": "🔻", "Q": "🟢", "X": "🚀", "A": "🟡", "C": "💪"}


def _nan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def px(x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    if x >= 1000:
        return f"{x:,.2f}"
    if x >= 1:
        return f"{x:,.4f}".rstrip("0").rstrip(".")
    return f"{x:.6g}"


def pct(x, d: int = 1, sign: bool = True) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:+.{d}f}%" if sign else f"{x:.{d}f}%"


def tv_link(symbol: str) -> str:
    return f'<a href="https://www.tradingview.com/chart/?symbol=BINANCE:{h(symbol)}.P">TV</a>'


def stop_level(r: pd.Series) -> float:
    atr = r.get("atr_4h")
    if atr is None or (isinstance(atr, float) and math.isnan(atr)) or atr <= 0:
        return r["close"] * 0.9
    return max(r["close"] - 1.5 * atr, r["close"] * 0.5)


def short_name(symbol: str) -> str:
    return symbol[:-4] if symbol.endswith("USDT") else symbol


def trade_line(lv) -> str:
    """🎯 LONG/SHORT entry · TP · SL · hold · R:R (lv = screener.Levels)."""
    side = "LONG" if lv.side > 0 else "SHORT"
    return (f"🎯 <b>{side}</b> vào <code>{px(lv.entry)}</code> · TP <code>{px(lv.tp)}</code> "
            f"({pct((lv.tp / lv.entry - 1) * 100)}) · SL <code>{px(lv.sl)}</code> ({pct((lv.sl / lv.entry - 1) * 100)})"
            f" · giữ tối đa {lv.hold_h}h · R:R {lv.rr:.1f}")


def screener_line(r: pd.Series) -> str:
    parts = []
    if not _nan(r.get("oi_usd")):
        parts.append(f"OI {usd(r['oi_usd'])}")
    if not _nan(r.get("oi_mcap")):
        parts.append(f"OI/vốn hoá {r['oi_mcap']:.2f}")
    if not _nan(r.get("qv24")):
        parts.append(f"Vol 24h {usd(r['qv24'])}")
    if not _nan(r.get("ls_acc")):
        parts.append(f"L/S tài khoản {r['ls_acc']:.2f}")
    if not _nan(r.get("top_acc")):
        parts.append(f"top trader {r['top_acc']:.2f}")
    return " · ".join(parts)


NOTE = {
    "R": "backtest 6 tháng ≈ +1%/lệnh sau phí, 7/7 tháng dương",
    "D": "backtest 2021–26 ≈ +1.5%/lệnh, thắng 54% (12 tháng qua chỉ +0.3%/lệnh)",
    "Q": "backtest 2021–26 ≈ +7%/lệnh, thắng 47%, ~17 lệnh/năm",
}


def format_fade(symbol: str, r: pd.Series, lv, alt7d: float, btc_note: Optional[str] = None,
                season: str = "", kind: str = "R", usdtd_30d: Optional[float] = None,
                btc_sma50: Optional[float] = None) -> str:
    """Short R/D and long Q alerts (trade setups with fixed TP/SL)."""
    mkt = f"alt trung vị 7d {pct(alt7d)}"
    if usdtd_30d is not None:
        mkt += f" · USDT.D 30d {pct(usdtd_30d)}"
    if btc_sma50 is not None:
        mkt += f" · BTC so TB50 {pct(btc_sma50)}"
    lines = [
        f"{KIND_ICON.get(kind, '🔻')} <b>{h(short_name(symbol))}</b> · {h(KIND_LABEL.get(kind, kind))}",
        trade_line(lv),
        f"Giá 24h {pct(r['chg_24h'])} · 7d {pct(r['chg_168h'])} · "
        f"Funding {pct(r['funding'] * 100, 3)} · RSI 4h {r['rsi_4h']:.0f}",
        mkt,
        screener_line(r),
        f"<i>{h(lv.how)} · {h(NOTE.get(kind, ''))}</i>",
        h(season),
    ]
    if kind == "D" and r.get("taker_1h") == r.get("taker_1h") and r.get("taker_1h") is not None:
        from altscan.config import CFG
        from altscan.screener import smart_ok
        ok = smart_ok(r, CFG)
        lines.insert(4, f"Smart money (đang theo dõi, chưa lọc lệnh): top trader TK {r.get('top_acc', float('nan')):.2f} · "
                        f"taker mua/bán 1h {r['taker_1h']:.2f} → {'✓ qua' if ok else '✗ không qua'}")
    if r.get("tags"):
        lines.append(f"⚠️ {h(r['tags'])}")
    if btc_note:
        lines.append(f"⚠️ {h(btc_note)}")
    lines.append(tv_link(symbol))
    return "\n".join(x for x in lines if x)


def format_hot(symbol: str, r: pd.Series, kind: str, btc_note: Optional[str] = None,
               track: Optional[Dict[str, float]] = None, lv=None, season: str = "") -> str:
    stop = stop_level(r)
    lines = [
        f"{KIND_ICON.get(kind, '🔥')} <b>{h(short_name(symbol))}</b> · {h(KIND_LABEL.get(kind, kind))} · "
        f"<b>X {r['X']:.0f}</b> · B {r['B']:.0f} · A {r['A']:.0f} · C {r['C']:.0f}",
        f"Giá <code>{px(r['close'])}</code> · 24h {pct(r['chg_24h'])} · 7d {pct(r['chg_168h'])}",
        f"Vol 1h x{r['vol_x']:.1f} · Vol 24h x{r['vol24_ratio']:.1f} · "
        f"OI 4h {pct(r['oi_chg_4h'])} · 24h {pct(r['oi_chg_24h'])} · Funding {pct(r['funding'] * 100, 3)}",
        f"RSI 4h {r['rsi_4h']:.0f} · Vô hiệu dưới <code>{px(stop)}</code> ({pct((stop / r['close'] - 1) * 100)}, 1.5 ATR 4h)",
    ]
    if lv is not None:
        lines[3] = f"RSI 4h {r['rsi_4h']:.0f}"
        lines.insert(1, trade_line(lv))
    scr = screener_line(r)
    if scr:
        lines.append(scr)
    if kind == "F" or (r.get("F") is not None and not _nan(r.get("F")) and r.get("F", 0) >= 70):
        brk = "đỉnh 72h" if r.get("brk15_72h") else ("đỉnh 24h" if r.get("brk15_24h") else "gần đỉnh")
        lines.insert(1, f"⏱ Nến 15m: F {r['F']:.0f} · phá {brk} · vol 15m x{r.get('vol_x15', float('nan')):.1f} · "
                        f"OI 1h {pct(r.get('oi15_chg_1h'))} · 15m {pct(r.get('chg_15m'))}")
    extra = []
    if r.get("tier") == "small":
        extra.append(f"🧊 Coin thanh khoản thấp (vol 24h {usd(r.get('qv24'))}): trượt giá cao, dễ bị làm giá")
    if r.get("sectors"):
        extra.append(f"Nhóm: {h(r['sectors'])}")
    if r.get("tags"):
        extra.append(f"⚠️ {h(r['tags'])}")
    if btc_note:
        extra.append(f"⚠️ {h(btc_note)}")
    if season:
        extra.append(h(season))
    lines += extra
    lines.append(tv_link(symbol))
    return "\n".join(lines)


def hot_header(n: int, track: Optional[Dict[str, float]] = None) -> str:
    head = f"🔥 <b>ALTSCAN HOT</b> · {n} coin · {now_vn():%d/%m %H:%M} VN"
    if track and track.get("n", 0) >= 10:
        head += (f"\n<i>Live đến nay: {track['n']} tín hiệu, đạt +20% trước −10%: {track['win']:.0f}%, "
                 f"dính −10% trước: {track['loss']:.0f}%</i>")
    else:
        head += ("\n<i>Bot chỉ tự vào short D và long ép short; long HOT chỉ để xem (backtest lỗ). "
                 "Tự xem chart trước khi vào lệnh.</i>")
    return head


def _line(i: int, s: str, r: pd.Series, key: str) -> str:
    return (f"{i}. <b>{h(short_name(s))}</b> {key} {r[key]:.0f} · {pct(r['chg_24h'], 0)} 24h · "
            f"OI {pct(r['oi_chg_24h'], 0)} · vol x{r['vol24_ratio']:.1f}"
            + (f" · ⚠️{h(r['tags'])}" if r.get("tags") else ""))


def usd(x) -> str:
    if _nan(x):
        return "—"
    return f"${x / 1e6:.1f}M" if x >= 1e6 else f"${x / 1e3:.0f}k"


def market_regime(table: pd.DataFrame) -> Dict[str, float]:
    """Alt-market state from the main tier: median 7d % change and share above EMA50(4h)."""
    t = table[table["tier"] != "small"] if "tier" in table else table
    breadth = float((t["close"] > t["ema50_4h"]).mean()) if "ema50_4h" in t else float("nan")
    return {"alt7d": float(t["chg_168h"].median()), "breadth": breadth}


def format_digest(table: pd.DataFrame, btc: pd.Series, cfg, hot_last: int = 0,
                  track: Optional[Dict[str, float]] = None) -> List[str]:
    small = table[table["tier"] == "small"] if "tier" in table else table.iloc[:0]
    t = table[table["tier"] != "small"] if "tier" in table else table
    up = (table["chg_24h"] > 0).mean() * 100
    top30 = t.sort_values("X", ascending=False).head(30)
    sec = Counter(x.strip() for s in top30["sectors"] for x in str(s).split(",") if x.strip())
    head = [
        f"📊 <b>ALTSCAN digest</b> · {now_vn():%d/%m %H:%M} VN · {len(t)} coin"
        + (f" + {len(small)} coin nhỏ" if len(small) else ""),
        f"BTC 24h {pct(btc.get('chg_24h'))} · 4h {pct(btc.get('chg_4h'))} · "
        f"Alt tăng 24h: {up:.0f}% · HOT {cfg.digest_every_h}h qua: {hot_last}",
    ]
    reg = market_regime(table)
    weak = reg["alt7d"] < cfg.fade_alt7d_max
    head.append(f"Thị trường alt: trung vị 7d {pct(reg['alt7d'])} · trên EMA50 4h {reg['breadth'] * 100:.0f}% · "
                + ("🔻 yếu (HOT dễ đảo chiều)" if weak else "🟢 không yếu"))
    if sec:
        head.append("Nhóm nóng (top 30): " + ", ".join(f"{h(k)} {v}" for k, v in sec.most_common(5)))
    if track and track.get("n", 0):
        head.append(f"Tín hiệu live đã chốt: {track['n']} · win {track['win']:.0f}% · loss {track['loss']:.0f}%")
    blocks = ["\n".join(head)]
    blocks.append("<b>Top điểm tổng (X)</b>\n" + "\n".join(
        _line(i + 1, s, r, "X") for i, (s, r) in enumerate(t.sort_values("X", ascending=False).head(cfg.digest_top).iterrows())))
    for k in ("B", "F", "A", "C"):
        if k not in t:
            continue
        rows = t.sort_values(k, ascending=False).head(cfg.digest_per_kind)
        if k == "F":
            rows = rows[rows["F"] >= 70]
            if rows.empty:
                continue
        note = " · theo dõi, chưa gửi riêng" if k == "F" and cfg.fast_mode != "alert" else ""
        blocks.append(f"<b>{KIND_ICON[k]} {h(KIND_LABEL[k])} ({k})</b>{note}\n" + "\n".join(
            _line(i + 1, s, r, k) for i, (s, r) in enumerate(rows.iterrows())))
    if len(small):
        rows = small.sort_values("X", ascending=False).head(cfg.digest_per_kind)
        blocks.append("<b>🧊 Coin nhỏ (ngoài top, thanh khoản thấp)</b> · chỉ để theo dõi\n" + "\n".join(
            _line(i + 1, s, r, "X") + f" · thanh khoản {usd(r.get('qv24'))}/24h" for i, (s, r) in enumerate(rows.iterrows())))
    blocks.append(FOOTER)
    return blocks


def format_daily(sig: pd.DataFrame, cfg, since: pd.Timestamp, shadow_kinds=()) -> List[str]:
    """sig: all signals in the DB. Yesterday's alerts + cumulative live stats (shadow kinds shown apart)."""
    allsig = sig
    if len(sig) and shadow_kinds:
        sig = sig[~sig["kind"].isin(shadow_kinds)]
    day = sig[sig["ts"] >= since] if len(sig) else sig
    lines = [f"📈 <b>ALTSCAN báo cáo ngày</b> · {now_vn():%d/%m} VN",
             f"Tín hiệu 24h qua: {len(day)}"]
    if len(sig):
        st = stats(sig)
        if st["n"]:
            lines.append(f"Đã chốt từ đầu: {st['n']} · win {st['win']:.0f}% · loss {st['loss']:.0f}% · "
                         f"max_up trung vị {st['max_up_med']:.1f}% (win = +{cfg.win_pct:g}% trước −{cfg.loss_pct:g}%/"
                         f"{cfg.horizon_h}h)")
            for k, g in sig.groupby("kind"):
                s2 = stats(g)
                if s2["n"]:
                    lines.append(f"  {h(KIND_LABEL.get(k, k))}: {s2['n']} · win {s2['win']:.0f}% · loss {s2['loss']:.0f}%")
    for k in shadow_kinds:
        g = allsig[allsig["kind"] == k] if len(allsig) else allsig
        if len(g):
            s2 = stats(g)
            res = f"đã chốt {s2['n']} · win {s2['win']:.0f}% · loss {s2['loss']:.0f}%" if s2["n"] else "chưa chốt"
            lines.append(f"🧪 {h(KIND_LABEL.get(k, k))} (shadow, không gửi): {len(g)} tín hiệu · {res}")
        open_ = sig[(sig["outcome"] == "open") & sig["max_up"].notna()]
        if len(open_):
            best = open_.sort_values("max_up", ascending=False).head(5)
            lines.append("Đang theo dõi, tăng mạnh nhất:")
            for _, r in best.iterrows():
                lines.append(f"  <b>{h(short_name(r['symbol']))}</b> {r['ts']:%d/%m %H:%M} UTC · "
                             f"max {pct(r['max_up'])} · min {pct(r['max_dn'])}")
    lines.append(FOOTER)
    return ["\n".join(lines)]
