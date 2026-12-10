"""
Account view + safety pause for the altscan auto-trader (Telegram commands and daily report).

Pause rule: after `PAUSE_LOSING_DAYS` completed VN days in a row whose realized bot PnL is negative (days with no
closed bot trade are skipped, they neither count nor break the streak), the executor stops opening new trades
until the user sends /resume (or /chaytiep). Open trades keep their exchange TP/SL. Manual positions in the same
account are never counted. Resuming sets a cutoff so the same streak does not re-pause.

Telegram (only the configured chat; see altscan.chatcmd):
    /taikhoan  account, positions (bot vs manual), today, streak, pause state
    /lenh [n]  last n bot trades (entry → exit, reason, PnL)        /thang · /thua  winning / losing trades
    /baocao    report for today (VN)                                /danhgia  should the bot keep running?
    /dung      pause new entries                                    /chaytiep resume
"""

from __future__ import annotations

import sqlite3
from html import escape as h
from typing import Dict, List, Optional, Tuple

import pandas as pd

PAUSE_LOSING_DAYS = 3
VN = "Asia/Ho_Chi_Minh"
K_PAUSED, K_RESUME_AFTER = "trade_paused", "trade_resume_after"


def vn_day(ts) -> str:
    return pd.Timestamp(ts).tz_convert(VN).strftime("%Y-%m-%d")


def _meta_get(db: sqlite3.Connection, key: str) -> Optional[str]:
    r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def _meta_set(db: sqlite3.Connection, key: str, value: Optional[str]) -> None:
    if value is None:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (key, value))
    db.commit()


def trades(db: sqlite3.Connection, mode: str) -> pd.DataFrame:
    cols = ["id", "symbol", "kind", "side", "qty", "entry", "tp", "sl", "notional", "opened", "closed", "status",
            "exit_reason", "pnl", "exit_px", "note"]
    try:
        rows = db.execute(f"SELECT {', '.join(cols)} FROM trades WHERE mode=? ORDER BY id", (mode,)).fetchall()
    except sqlite3.OperationalError:          # no trades table yet
        rows = []
    return pd.DataFrame([tuple(r) for r in rows], columns=cols)


def daily_pnl(t: pd.DataFrame) -> pd.Series:
    """Realized bot PnL per VN day (closed trades with a booked PnL), oldest first."""
    c = t[(t.status == "closed") & t.pnl.notna() & t.closed.notna()]
    if c.empty:
        return pd.Series(dtype=float, index=pd.Index([], dtype=object))
    return c.groupby(c.closed.map(vn_day)).pnl.sum().sort_index()


def losing_streak(t: pd.DataFrame, now, after: Optional[str] = None) -> List[Tuple[str, float]]:
    """Most recent run of negative completed days (before today VN), newest last; only days > `after`."""
    d = daily_pnl(t)
    d = d[d.index < vn_day(now)]
    if after:
        d = d[d.index > after]
    run: List[Tuple[str, float]] = []
    for day, v in reversed(list(d.items())):
        if v < 0:
            run.insert(0, (day, float(v)))
        else:
            break
    return run


def paused(db: sqlite3.Connection) -> Optional[str]:
    return _meta_get(db, K_PAUSED)


def pause(db: sqlite3.Connection, reason: str) -> None:
    _meta_set(db, K_PAUSED, reason)


def resume(db: sqlite3.Connection, now) -> None:
    _meta_set(db, K_PAUSED, None)
    _meta_set(db, K_RESUME_AFTER, vn_day(pd.Timestamp(now) - pd.Timedelta(days=1)))  # old streak no longer counts


def check_pause(db: sqlite3.Connection, mode: str, now) -> Optional[str]:
    """Pause when the losing-day streak reaches the limit. Returns the Telegram text when it just paused."""
    if paused(db):
        return None
    run = losing_streak(trades(db, mode), now, _meta_get(db, K_RESUME_AFTER))
    if len(run) < PAUSE_LOSING_DAYS:
        return None
    days = " · ".join(f"{d[5:]} {v:+.2f}" for d, v in run)
    pause(db, f"thua {len(run)} ngày liền ({days})")
    total = sum(v for _, v in run)
    return (f"⏸ BOT TẠM DỪNG VÀO LỆNH MỚI: thua {len(run)} ngày liền ({days}; tổng {total:+.2f} USDT). "
            "Lệnh đang mở vẫn giữ TP/SL trên sàn. Xem /danhgia, /thua rồi nhắn /chaytiep để chạy lại.")


# --------------------------------------------------------------------------- formatting (HTML)

def _side(s) -> str:
    return "LONG" if int(s) > 0 else "SHORT"


def _why(r) -> str:
    if r.status == "open":
        return "đang mở"
    if r.status == "error":
        return "lỗi"
    if r.exit_reason == "time":
        return "hết giờ"
    if pd.isna(r.pnl):
        return "TP/SL"
    return "chốt lời" if r.pnl >= 0 else "cắt lỗ"


def _trade_line(r) -> str:
    t0 = pd.Timestamp(r.opened).tz_convert(VN).strftime("%d/%m %H:%M")
    t1 = f"→{pd.Timestamp(r.closed).tz_convert(VN).strftime('%d/%m %H:%M')}" if isinstance(r.closed, str) else ""
    px = f"{r.entry:g}" + (f"→{r.exit_px:g}" if pd.notna(r.exit_px) else "")
    pnl = f" <b>{r.pnl:+.2f}</b>" if pd.notna(r.pnl) else ""
    icon = "⏳" if r.status == "open" else ("⚠️" if r.status == "error" else ("🟢" if pd.notna(r.pnl) and r.pnl >= 0 else "🔴"))
    return (f"{icon} {h(r.symbol.replace('USDT', ''))} {_side(r.side)} ${r.notional:,.0f} · {px} · "
            f"{_why(r)}{pnl} · {t0}{t1}")


def fmt_trades(t: pd.DataFrame, n: int = 10, only: Optional[str] = None) -> str:
    x = t[t.status != "error"] if only else t
    if only == "win":
        x, title = x[x.pnl > 0], "🟢 Lệnh thắng"
    elif only == "loss":
        x, title = x[x.pnl <= 0], "🔴 Lệnh thua"
    else:
        title = "📜 Lịch sử lệnh bot"
    if x.empty:
        return f"{title}: chưa có lệnh."
    x = x.tail(n)
    lines = [f"<b>{title}</b> ({len(x)} gần nhất)"] + [_trade_line(r) for r in x.itertuples()]
    if only:
        lines.append(f"Tổng {len(x)} lệnh: <b>{x.pnl.sum():+.2f} USDT</b>")
    return "\n".join(lines)


def stats(t: pd.DataFrame) -> Dict[str, float]:
    c = t[(t.status == "closed") & t.pnl.notna()]
    w, l = c[c.pnl > 0], c[c.pnl <= 0]
    return {"n": len(c), "win": len(w), "loss": len(l), "pnl": float(c.pnl.sum()),
            "avg_win": float(w.pnl.mean()) if len(w) else 0.0, "avg_loss": float(l.pnl.mean()) if len(l) else 0.0,
            "wr": len(w) / len(c) if len(c) else 0.0}


def fmt_account(client, db: sqlite3.Connection, mode: str, now, tc=None) -> str:
    t = trades(db, mode)
    lines = [f"💼 <b>Tài khoản bot</b> ({h(mode)})"]
    try:
        eq, av, pos = client.equity_usdt(), client.available_usdt(), client.positions()
        lines.append(f"Vốn <b>{eq:,.2f}</b> USDT · khả dụng {av:,.2f}")
        bot_open = set(t[t.status == "open"].symbol)
        if pos:
            upnl = sum(p["upnl"] for p in pos.values())
            lines.append(f"Vị thế {len(pos)} · chưa chốt <b>{upnl:+.2f}</b> USDT")
            for s, p in pos.items():
                tag = "bot" if s in bot_open else "tay"
                lines.append(f"  {'⬆️' if p['amt'] > 0 else '⬇️'} {h(s.replace('USDT', ''))} ({tag}) "
                             f"${abs(p['amt']) * p['mark']:,.0f} · {p['entry']:g}→{p['mark']:g} · {p['upnl']:+.2f}")
        else:
            lines.append("Không có vị thế mở")
        start = _meta_get(db, f"trade_day_start_{mode}_{vn_day(now)}")
        if start:
            chg = eq - float(start)
            lim = f" / dừng ở −{tc.daily_loss_pct:g}%" if tc else ""
            lines.append(f"Hôm nay: vốn {chg:+.2f} USDT ({chg / float(start):+.1%}{lim})")
    except Exception as e:  # noqa: BLE001
        lines.append(f"⚠️ không đọc được sàn: {h(str(e)[:120])}")
    d = daily_pnl(t)
    today = d.get(vn_day(now), 0.0)
    lines.append(f"Đã chốt hôm nay: {today:+.2f} USDT")
    lines.append(_status_line(db, t, now))
    if tc:
        size = (f"{tc.notional_pct:g}% vốn/lệnh" if getattr(tc, "notional_pct", None) else
                f"${tc.fixed_notional_usdt:,.0f}/lệnh" if tc.fixed_notional_usdt else f"rủi ro {tc.risk_pct:g}%/lệnh")
        lines.append(f"Cấu hình: {size} · {tc.margin_mode} · tối đa {tc.max_positions} lệnh bot "
                     f"· dừng ngày −{tc.daily_loss_pct:g}% · dừng hẳn sau {PAUSE_LOSING_DAYS} ngày thua")
        lines.append("Chiến lược: short D (TP −18% / SL +10% / 72h) + long ép short (TP +40% / SL −10% / 72h, "
                     "chỉ khi BTC trên TB50)")
    return "\n".join(lines)


def _status_line(db, t, now) -> str:
    p = paused(db)
    if p:
        return f"⏸ <b>ĐANG TẠM DỪNG</b>: {h(p)} → /chaytiep để chạy lại"
    run = losing_streak(t, now, _meta_get(db, K_RESUME_AFTER))
    return f"▶️ Đang chạy · chuỗi ngày thua: {len(run)}/{PAUSE_LOSING_DAYS}"


def fmt_report(client, db: sqlite3.Connection, mode: str, now, day: Optional[str] = None) -> str:
    """Money + trades for one VN day (default today)."""
    day = day or vn_day(now)
    t = trades(db, mode)
    closed = t[(t.status == "closed") & t.closed.notna()]
    closed = closed[closed.closed.map(vn_day) == day]
    opened = t[t.opened.map(vn_day) == day] if len(t) else t
    lines = [f"📅 <b>Báo cáo bot {day[8:]}/{day[5:7]}</b> ({h(mode)})"]
    start = _meta_get(db, f"trade_day_start_{mode}_{day}")
    try:
        eq = client.equity_usdt()
        lines.append(f"Vốn hiện tại <b>{eq:,.2f}</b> USDT"
                     + (f" · đầu ngày {float(start):,.2f} ({eq - float(start):+.2f})" if start else ""))
    except Exception as e:  # noqa: BLE001
        lines.append(f"⚠️ không đọc được vốn: {h(str(e)[:120])}")
    s = stats(closed)
    lines.append(f"Vào {len(opened)} lệnh · đóng {len(closed)} · thắng {s['win']} / thua {s['loss']} · "
                 f"<b>{s['pnl']:+.2f} USDT</b>")
    for r in closed.itertuples():
        lines.append(_trade_line(r))
    still = t[t.status == "open"]
    if len(still):
        try:
            pos = client.positions()
            upnl = sum(pos[x]["upnl"] for x in still.symbol if x in pos)
            tail = f" · chưa chốt {upnl:+.2f} USDT"
        except Exception:  # noqa: BLE001
            tail = ""
        lines.append(f"Đang mở {len(still)}: " + ", ".join(h(x.replace("USDT", "")) for x in still.symbol) + tail)
    a = stats(t)
    if a["n"]:
        lines.append(f"Lũy kế {a['n']} lệnh · thắng {a['wr']:.0%} · <b>{a['pnl']:+.2f} USDT</b>")
    lines.append(_status_line(db, t, now))
    return "\n".join(lines)


def fmt_review(client, db: sqlite3.Connection, mode: str, now, tc=None) -> str:
    """Rule-based read of whether to keep running (facts first; the call stays with the user)."""
    t = trades(db, mode)
    a = stats(t)
    d = daily_pnl(t)
    run = losing_streak(t, now, _meta_get(db, K_RESUME_AFTER))
    lines = ["🧭 <b>Đánh giá bot</b>"]
    if not a["n"]:
        return "\n".join(lines + ["Chưa có lệnh nào đóng — chưa đủ dữ liệu.", _status_line(db, t, now)])
    exp = a["pnl"] / a["n"]
    lines += [f"{a['n']} lệnh đóng · thắng {a['win']} ({a['wr']:.0%}) · thua {a['loss']}",
              f"TB thắng {a['avg_win']:+.2f} · TB thua {a['avg_loss']:+.2f} · kỳ vọng {exp:+.2f} USDT/lệnh",
              f"Tổng <b>{a['pnl']:+.2f} USDT</b> · {len(d)} ngày có lệnh, {int((d < 0).sum())} ngày âm"]
    eq = None
    try:
        eq = client.equity_usdt()
    except Exception:  # noqa: BLE001
        pass
    flags = []
    if paused(db):
        flags.append(f"đang tạm dừng: {paused(db)}")
    if len(run) >= 2:
        flags.append(f"{len(run)} ngày thua liền")
    if a["n"] >= 10 and exp < 0:
        flags.append("kỳ vọng âm sau ≥ 10 lệnh")
    if eq and a["pnl"] < -0.2 * (eq - a["pnl"]):
        flags.append("lỗ lũy kế > 20% vốn")
    if a["n"] < 10:
        verdict = "Chưa đủ 10 lệnh để kết luận; cứ chạy và theo dõi."
    elif flags:
        verdict = "Nên xem lại trước khi chạy tiếp (" + "; ".join(flags) + "). Backtest 2021–26: short D +1.5%/lệnh, long ép short +7%/lệnh."
    else:
        verdict = "Các chỉ số trong ngưỡng; có thể chạy tiếp."
    if flags and a["n"] < 10:
        verdict += " Cảnh báo: " + "; ".join(flags) + "."
    by = t[(t.status == "closed") & t.pnl.notna()].groupby("side").pnl.agg(["count", "sum"])
    for side, r in by.iterrows():
        lines.append(f"{_side(side)}: {int(r['count'])} lệnh · {r['sum']:+.2f} USDT")
    lines += [f"👉 {h(verdict)}", _status_line(db, t, now)]
    return "\n".join(lines)


def fmt_strategy(db, cfg=None) -> str:
    """/chienluoc: the two traded setups and whether the market allows each one right now (state from the last scan)."""
    import json
    from altscan.config import CFG
    cfg = cfg or CFG
    raw = _meta_get(db, "strategy_state")
    st = json.loads(raw) if raw else {}
    alt7d, u30, b50 = st.get("alt7d"), st.get("usdtd_30d"), st.get("btc_vs50")
    f = lambda x, d=1: "—" if x is None else f"{x:+.{d}f}%"
    weak = (alt7d is not None and alt7d < cfg.fade_alt7d_max) or (u30 is not None and u30 > (cfg.fade_usdtd_30d_min or 0))
    strong = alt7d is not None and alt7d > cfg.sq_alt7d_min and b50 is not None and b50 > 0
    lines = [
        "🧭 <b>Chiến lược bot</b> (từ 10/12/2026)",
        f"Thị trường lúc quét gần nhất{(' ' + h(st['ts'])) if st.get('ts') else ''}: alt trung vị 7d {f(alt7d)} · "
        f"USDT.D 30d {f(u30, 2)} · BTC so TB50 {f(b50)}",
        "",
        f"🔻 <b>Short D</b> {'✅ đang mở cửa' if weak else '⏸ chưa đủ điều kiện thị trường'}",
        f"Coin HOT + (alt 7d &lt; 0 hoặc USDT.D 30d tăng) + L/S tài khoản ≥ {cfg.fade_ls_min:g} + OI ≥ $2M",
        f"TP −{cfg.fade_tp_pct:g}% · SL +{cfg.fade_sl_pct:g}% · giữ tối đa {cfg.fade_hold_h}h · "
        "backtest +1.5%/lệnh, thắng 54%",
        "",
        f"🟢 <b>Long ép short</b> {'✅ đang mở cửa' if strong else '⏸ chưa đủ điều kiện thị trường'}",
        f"Coin HOT + alt 7d &gt; 0 + BTC trên TB50 ngày + L/S tài khoản ≤ {cfg.sq_ls_max:g} + OI ≥ $2M",
        f"TP +{cfg.sq_tp_pct:g}% · SL −{cfg.sq_sl_pct:g}% · giữ tối đa {cfg.sq_hold_h}h · "
        "backtest +7%/lệnh, thắng 47%, ~17 lệnh/năm",
        "",
        "🔥 Long HOT khác: chỉ báo tin, bot không vào (backtest lỗ).",
        "Vốn: 25% vốn/lệnh (lãi kép) · tối đa 6 lệnh bot · cross · dừng ngày −10% · tự dừng sau 3 ngày thua.",
    ]
    return "\n".join(lines)


COMPARE_SINCE = "2026-12-10T05:00:00Z"   # start of the backtest-faithful (Binance) vs old (OKX demo) comparison


def fmt_compare(db, since: str = COMPARE_SINCE) -> str:
    """/sosanh: new selection (D/Q, Binance live) vs old selection (DO/QO = HOT with OI, OKX demo)."""
    from altscan.config import CFG
    lines = [f"⚖️ <b>So sánh chiến lược</b> từ {pd.Timestamp(since).tz_convert('Asia/Ho_Chi_Minh'):%d/%m %H:%M} VN",
             "<i>Mới = đúng backtest (Binance tiền thật) · Cũ = HOT có OI (OKX demo)</i>"]
    sig = pd.read_sql_query("SELECT kind, outcome, ret_72h FROM signals WHERE ts >= ? AND kind IN ('D','Q','DO','QO')",
                            db, params=(since,))
    tp = {"D": CFG.fade_tp_pct, "DO": CFG.fade_tp_pct, "Q": CFG.sq_tp_pct, "QO": CFG.sq_tp_pct}
    sl = {"D": CFG.fade_sl_pct, "DO": CFG.fade_sl_pct, "Q": CFG.sq_sl_pct, "QO": CFG.sq_sl_pct}
    lines.append("")
    lines.append("<b>Tín hiệu</b> (theo giá, mọi coin, chưa tính phí):")
    for name, ks in (("Mới", ("D", "Q")), ("Cũ", ("DO", "QO"))):
        x = sig[sig["kind"].isin(ks)]
        done = x[x["outcome"] != "open"]
        r = [tp[k] if o == "win" else -sl[k] if o == "loss" else (v or 0.0)
             for k, o, v in zip(done["kind"], done["outcome"], done["ret_72h"])]
        avg = f" · TB {sum(r) / len(r):+.2f}%/lệnh" if r else ""
        lines.append(f"{name}: {len(x)} tín hiệu · xong {len(done)} (chốt lời {(done['outcome'] == 'win').sum()}, "
                     f"cắt lỗ {(done['outcome'] == 'loss').sum()}, hết giờ {(done['outcome'] == 'flat').sum()}){avg}")
    sm = pd.read_sql_query("SELECT kind, tags, outcome, ret_72h FROM signals WHERE ts >= ? AND kind IN ('D','DO')",
                           db, params=(since,))
    if len(sm):
        lines.append("")
        lines.append("<b>Bộ lọc smart money cho short D</b> (chỉ theo dõi):")
        for name, k in (("Mới", "D"), ("Cũ", "DO")):
            for lab, mark in (("qua ✓", "SM ✓"), ("không qua ✗", "SM ✗")):
                x = sm[(sm["kind"] == k) & sm["tags"].fillna("").str.contains(mark, regex=False)]
                if not len(x):
                    continue
                done = x[x["outcome"] != "open"]
                r = [tp[k] if o == "win" else -sl[k] if o == "loss" else (v or 0.0)
                     for o, v in zip(done["outcome"], done["ret_72h"])]
                lines.append(f"{name} {lab}: {len(x)} tín hiệu · xong {len(done)}"
                             + (f" · TB {sum(r) / len(r):+.2f}%/lệnh" if r else ""))
    tr = pd.read_sql_query("SELECT mode, kind, status, pnl, notional FROM trades WHERE opened >= ?", db, params=(since,))
    lines.append("")
    lines.append("<b>Lệnh thật</b> (sau phí, funding):")
    for name, mode, ks in (("Mới · Binance", "live", ("D", "Q")), ("Cũ · OKX demo", "okx-demo", ("DO", "QO"))):
        x = tr[(tr["mode"] == mode) & tr["kind"].isin(ks)]
        c = x[x["pnl"].notna()]
        pct = (c["pnl"] / c["notional"] * 100) if len(c) else pd.Series(dtype=float)
        lines.append(f"{name}: {len(x)} lệnh · đang mở {(x['status'] == 'open').sum()} · đã chốt {len(c)}"
                     + (f" · thắng {(c['pnl'] > 0).sum()} · {c['pnl'].sum():+.2f} USDT · TB {pct.mean():+.2f}%/lệnh"
                        if len(c) else ""))
    lines.append("<i>Backtest 5 năm: mới +1.44%/lệnh short, +5.9% long · cũ +0.74% short, +1.7% long.</i>")
    return "\n".join(lines)
