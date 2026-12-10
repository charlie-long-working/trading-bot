"""
Telegram coin check: send the altscan bot a coin and get its state, reference TP/SL and a hold / take-profit /
cut read from price structure + flow (OI, funding, long/short ratios, taker flow).

    APE                    → state of APEUSDT
    APE 0.0456             → also P&L and a verdict for a LONG from 0.0456
    APE 0.0456 short       → same for a SHORT (s / short / sell)
    /check APE 0.0456      → same; /help lists the syntax

Runs as a daemon thread inside altscan.run (long-polls getUpdates). Only the configured TELEGRAM_CHAT_ID is
answered; everything else is ignored. Levels are rule-of-thumb references, not a backtested exit model.

    PYTHONPATH=. .venv/bin/python -m altscan.chatcmd APE 0.0456      # print the reply, no Telegram
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from html import escape as h
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import requests

from data_loaders.binance_futures import BinanceFutures

log = logging.getLogger("altscan.chat")
SHORT_WORDS = {"s", "short", "sell", "ban", "bán"}
LONG_WORDS = {"l", "long", "buy", "mua"}
HELP = ("🔎 <b>Tra coin</b>: nhắn tên coin, kèm entry nếu đang có lệnh.\n"
        "<code>APE</code> · <code>APE 0.0456</code> (long) · <code>APE 0.0456 short</code>\n"
        "Bot trả giá, dòng tiền (OI, funding, L/S), mốc TP/SL tham khảo và nên giữ / chốt / cắt.\n"
        "🌱☀️🍂❄️ <code>mùa</code> (hoặc /mua): mùa BTC hiện tại, nên làm gì, bộ lọc long/short.\n"
        "💼 <b>Bot giao dịch</b>: /taikhoan vốn, vị thế, trạng thái · /baocao hôm nay (/baocao homqua) · "
        "/lenh [n] lịch sử vào/ra · /thang · /thua · /danhgia có nên chạy tiếp · /dung tạm dừng · /chaytiep chạy lại\n"
        "🧭 /chienluoc: luật vào lệnh và thị trường đang cho short D / long ép short hay chưa\n"
        "⚖️ /sosanh: chiến lược mới (Binance) so với bản cũ (OKX demo)")
SEASON_RE = re.compile(r"^/?(mùa|mua|season|seasons)\b", re.I)
ACCOUNT_RE = re.compile(r"^/(taikhoan|tk|account|baocao|report|lenh|lichsu|history|thang|win|thua|loss|danhgia|review|"
                        r"dung|pause|chaytiep|resume|chienluoc|strategy|sosanh|compare)(?:@\w+)?\b\s*(.*)$", re.I)


# --------------------------------------------------------------------------- parsing

@dataclass
class Query:
    base: str
    entry: Optional[float] = None
    side: int = 1                       # 1 long, -1 short


def parse(text: str) -> Optional[Query]:
    """'APE', 'ape 0,0456', '/check APE 0.0456 short', 'APEUSDT 0.0456 s' → Query; None if not a coin query."""
    t = (text or "").strip()
    if not t or len(t) > 80:
        return None
    t = re.sub(r"^/(check|c|coin)(@\w+)?\s*", "", t, flags=re.I)
    parts = t.replace(",", ".").split()
    if not parts or not re.fullmatch(r"[A-Za-z0-9]{1,20}", parts[0]):
        return None
    base = parts[0].upper()
    base = re.sub(r"(USDT|-USDT-SWAP|-USDT)$", "", base) or base
    q = Query(base=base)
    for p in parts[1:]:
        w = p.lower()
        if w in SHORT_WORDS:
            q.side = -1
        elif w in LONG_WORDS:
            q.side = 1
        else:
            try:
                v = float(p)
            except ValueError:
                return None
            if v <= 0:
                return None
            q.entry = v
    return q


class SymbolMap:
    """Coin base → Binance USDT perpetual ('PEPE' → '1000PEPEUSDT'); refreshed every 6h."""

    def __init__(self, client: BinanceFutures):
        self.client, self.syms, self.at = client, set(), 0.0

    def resolve(self, base: str) -> Optional[str]:
        if time.time() - self.at > 6 * 3600 or not self.syms:
            info = self.client.exchange_info()
            self.syms = {s["symbol"] for s in info.get("symbols", [])
                         if s.get("contractType") == "PERPETUAL" and s.get("quoteAsset") == "USDT"
                         and s.get("status") == "TRADING"}
            self.at = time.time()
        for cand in (f"{base}USDT", f"1000{base}USDT", f"1000000{base}USDT", f"1M{base}USDT"):
            if cand in self.syms:
                return cand
        return None


# --------------------------------------------------------------------------- data

def snapshot(c: BinanceFutures, sym: str) -> Dict[str, float]:
    t = c.get("/fapi/v1/ticker/24hr", {"symbol": sym})
    px = float(t["lastPrice"])
    k4 = c.klines(sym, "4h", 50)
    hi, lo, cl = (k4[x].to_numpy(float) for x in ("high", "low", "close"))
    tr = np.maximum(hi[1:] - lo[1:], np.maximum(abs(hi[1:] - cl[:-1]), abs(lo[1:] - cl[:-1])))
    k1 = c.klines(sym, "1h", 49)
    qv = k1["quote_volume"].to_numpy(float)
    oi = c.oi_hist(sym, "1h", 25)
    oiv = oi["oi_value"].to_numpy(float) if "oi_value" in oi else np.array([])
    acc = c.get(c.LS_ENDPOINTS["ls_acc"], {"symbol": sym, "period": "1h", "limit": 25})
    top = c.get(c.LS_ENDPOINTS["top_pos"], {"symbol": sym, "period": "1h", "limit": 1})
    tk = c.get("/futures/data/takerlongshortRatio", {"symbol": sym, "period": "1h", "limit": 2})
    fund = float(c.get("/fapi/v1/premiumIndex", {"symbol": sym})["lastFundingRate"])
    nan = float("nan")
    return {
        "px": px, "chg24": float(t["priceChangePercent"]),
        "atr": float(tr[-14:].mean()) if len(tr) >= 14 else nan,
        "hi3d": float(hi[-18:].max()), "lo3d": float(lo[-18:].min()),
        "hi7d": float(hi[-42:].max()), "lo7d": float(lo[-42:].min()),
        "qv24": float(qv[-24:].sum()), "qv_chg": (qv[-24:].sum() / qv[-48:-24].sum() - 1) * 100 if qv[-48:-24].sum() else nan,
        "oi": float(oiv[-1]) if len(oiv) else nan,
        "oi1h": (oiv[-1] / oiv[-2] - 1) * 100 if len(oiv) >= 2 and oiv[-2] else nan,
        "oi24": (oiv[-1] / oiv[0] - 1) * 100 if len(oiv) >= 2 and oiv[0] else nan,
        "fund": fund * 100,
        "ls": float(acc[-1]["longShortRatio"]) if acc else nan,
        "ls24": float(acc[0]["longShortRatio"]) if acc else nan,
        "top": float(top[-1]["longShortRatio"]) if top else nan,
        "taker": float(np.mean([float(x["buySellRatio"]) for x in tk])) if tk else nan,
    }


# --------------------------------------------------------------------------- read

def levels(s: Dict[str, float], side: int) -> Tuple[float, float, float]:
    """Reference SL / TP1 / TP2 from the current price: SL ~2 ATR(4h) or the 3-day extreme if nearer (but ≥ 1 ATR);
    TP1 the 3-day extreme beyond price (else 2 ATR), TP2 the 7-day extreme within 8 ATR (else 4 ATR)."""
    px, atr = s["px"], s["atr"]
    if not np.isfinite(atr) or atr <= 0:
        atr = px * 0.03
    if side > 0:
        sl = min(max(px - 2 * atr, s["lo3d"]), px - atr)
        tp1 = s["hi3d"] if s["hi3d"] > px + 0.5 * atr else px + 2 * atr
        tp2 = s["hi7d"] if px + 4 * atr < s["hi7d"] <= px + 8 * atr else px + 4 * atr
    else:
        sl = max(min(px + 2 * atr, s["hi3d"]), px + atr)
        tp1 = s["lo3d"] if s["lo3d"] < px - 0.5 * atr else px - 2 * atr
        tp2 = s["lo7d"] if px - 8 * atr <= s["lo7d"] < px - 4 * atr else px - 4 * atr
        tp2 = max(tp2, px * 0.05)
    return sl, tp1, max(tp1, tp2) if side > 0 else min(tp1, tp2)


def flow(s: Dict[str, float], side: int) -> Tuple[List[str], List[str]]:
    """(for, against) the position's direction, as short Vietnamese reasons."""
    pro, con = [], []
    ls, top, oi24, ch, f, tk = s["ls"], s["top"], s["oi24"], s["chg24"], s["fund"], s["taker"]
    up = side > 0
    if np.isfinite(oi24) and oi24 >= 5:
        (pro if (ch > 0) == up else con).append(f"OI +{oi24:.0f}%/24h: tiền mới vào theo hướng {'tăng' if ch > 0 else 'giảm'}")
    if np.isfinite(oi24) and oi24 <= -5 and (ch > 0) == up:
        con.append(f"OI {oi24:.0f}%/24h: giá chạy nhờ phe kia đóng lệnh, thiếu tiền mới")
    if np.isfinite(ls):
        if ls >= 2:
            (con if up else pro).append(f"đám đông long rất đông (L/S {ls:.2f})")
        elif ls <= 1.0:
            (pro if up else con).append(f"đám đông nghiêng short (L/S {ls:.2f})")
    if np.isfinite(top) and np.isfinite(ls) and abs(top - ls) >= 0.25:
        whales_long = top > ls
        (pro if whales_long == up else con).append(
            f"top trader {'long mạnh hơn' if whales_long else 'ít long hơn'} đám đông ({top:.2f} vs {ls:.2f})")
    if np.isfinite(f):
        if f <= -0.05:
            (pro if up else con).append(f"funding {f:.3f}%: short trả phí, dễ ép short")
        elif f >= 0.05:
            (con if up else pro).append(f"funding +{f:.3f}%: long trả phí đắt")
    if np.isfinite(tk):
        if tk <= 0.8:
            (con if up else pro).append(f"2h qua bán chủ động áp đảo ({tk:.2f})")
        elif tk >= 1.25:
            (pro if up else con).append(f"2h qua mua chủ động áp đảo ({tk:.2f})")
    return pro, con


def verdict(s: Dict[str, float], q: Query, lv: Tuple[float, float, float], pro: List[str], con: List[str]) -> str:
    px, (sl, tp1, _), side = s["px"], lv, q.side
    atr = s["atr"] if np.isfinite(s["atr"]) and s["atr"] > 0 else px * 0.03
    weak = len(con) > len(pro)
    if q.entry is None:
        return ("Dòng tiền đang ngược hướng, chưa nên vào." if weak else
                "Dòng tiền ủng hộ; nếu vào, đặt SL theo mốc bên dưới." if len(pro) > len(con) else
                "Dòng tiền trung tính, chưa có lợi thế rõ.")
    pnl = side * (px / q.entry - 1) * 100
    if pnl < 0 and side * (q.entry - px) >= 2 * atr and weak:
        return "✂️ Đang lỗ sâu (≥ 2 ATR) và dòng tiền ngược: cân nhắc cắt."
    if pnl > 0 and abs(tp1 - px) <= 0.5 * atr:
        return "💰 Sát cản TP1: cân nhắc chốt một phần, dời SL về entry."
    if pnl > 0 and weak and side * (px - q.entry) >= 0.5 * atr:
        return "💰 Đang lãi nhưng dòng tiền yếu: cân nhắc chốt một phần, dời SL về entry."
    if pnl < 0 and weak:
        return "⚠️ Đang lỗ và dòng tiền ngược: giữ SL chặt, không nới SL."
    if pnl > 0 and side * (px - q.entry) >= 2 * atr:
        return "✅ Lãi ≥ 2 ATR, dòng tiền chưa xấu: giữ, dời SL về entry để không lỗ."
    if len(pro) > len(con):
        return "✅ Dòng tiền ủng hộ: giữ theo kế hoạch."
    if weak:
        return "➖ Dòng tiền hơi yếu: giữ SL, chưa nên thêm lệnh."
    return "➖ Trung tính: giữ SL, chưa có lý do chốt hay cắt."


def _p(x: float) -> str:
    if not np.isfinite(x):
        return "—"
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.4g}"


def _pct(a: float, b: float, side: int = 1) -> str:
    return f"{side * (a / b - 1) * 100:+.1f}%"


def reply(c: BinanceFutures, smap: SymbolMap, q: Query, last_signal: Optional[dict] = None) -> str:
    sym = smap.resolve(q.base)
    if sym is None:
        return f"Không thấy <b>{h(q.base)}</b> trên Binance futures USDT. Gõ đúng mã coin, ví dụ <code>APE</code>."
    s = snapshot(c, sym)
    lv = levels(s, q.side)
    pro, con = flow(s, q.side)
    px, sd = s["px"], q.side
    side_txt = "LONG" if sd > 0 else "SHORT"
    lines = [f"🔎 <b>{h(sym)}</b> {_p(px)} · 24h {s['chg24']:+.1f}% · ATR4h {s['atr'] / px * 100:.1f}%"]
    if q.entry:
        lines.append(f"Lệnh {side_txt} từ {_p(q.entry)}: <b>{_pct(px, q.entry, sd)}</b>")
    lines.append(f"OI ${s['oi'] / 1e6:.1f}M (1h {s['oi1h']:+.1f}%, 24h {s['oi24']:+.0f}%) · funding {s['fund']:+.3f}% · "
                 f"vol 24h ${s['qv24'] / 1e6:.0f}M ({s['qv_chg']:+.0f}%)")
    lines.append(f"L/S tài khoản {s['ls']:.2f} (24h trước {s['ls24']:.2f}) · top trader vị thế {s['top']:.2f} · "
                 f"mua/bán chủ động 2h {s['taker']:.2f}")
    lines.append(f"Cấu trúc: 3 ngày {_p(s['lo3d'])}–{_p(s['hi3d'])} · 7 ngày {_p(s['lo7d'])}–{_p(s['hi7d'])}")
    if pro:
        lines.append("👍 " + "; ".join(h(x) for x in pro))
    if con:
        lines.append("👎 " + "; ".join(h(x) for x in con))
    sl, tp1, tp2 = lv
    ref = q.entry or px
    tps = f"TP1 {_p(tp1)} ({_pct(tp1, ref, sd)}) · TP2 {_p(tp2)} ({_pct(tp2, ref, sd)})" if _p(tp1) != _p(tp2) \
        else f"TP {_p(tp1)} ({_pct(tp1, ref, sd)})"
    lines.append(f"🎯 {side_txt} tham khảo: SL {_p(sl)} ({_pct(sl, ref, sd)}) · {tps}" + (" — % tính từ entry" if q.entry else ""))
    lines.append("<b>" + h(verdict(s, q, lv, pro, con)) + "</b>")
    if last_signal:
        ls_ = last_signal
        lines.append(f"Bot báo gần nhất: {h(str(ls_.get('kind')))} {h(str(ls_.get('ts', ''))[:16]).replace('T', ' ')} UTC "
                     f"giá {_p(float(ls_.get('price') or 0))}"
                     + (f", TP {_p(float(ls_['target']))} / SL {_p(float(ls_['stop']))}" if ls_.get("target") and ls_.get("stop") else ""))
    lines.append("<i>Mốc theo cấu trúc giá + dòng tiền, chưa backtest. Không phải lời khuyên đầu tư.</i>")
    return "\n".join(lines)


# --------------------------------------------------------------------------- Telegram loop

def _season_msg(db_path: Path) -> Optional[str]:
    """Latest season brief written by the scanner loop (meta key season_msg)."""
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        r = con.execute("SELECT value FROM meta WHERE key='season_msg'").fetchone()
        con.close()
        return r[0] if r else None
    except Exception:  # noqa: BLE001
        return None


def _last_signal(db_path: Path, sym: str) -> Optional[dict]:
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        r = con.execute("SELECT kind, ts, price, target, stop FROM signals WHERE symbol=? AND sent=1 "
                        "ORDER BY id DESC LIMIT 1", (sym,)).fetchone()
        con.close()
        return dict(r) if r else None
    except Exception:  # noqa: BLE001 — optional context only
        return None


class ChatLoop:
    def __init__(self, token: str, chat_id: str, db_path: Path, client: Optional[BinanceFutures] = None,
                 send: Optional[Callable[[str, str], None]] = None):
        self.token, self.chat_id, self.db_path = token, str(chat_id), Path(db_path)
        self.s = requests.Session()
        self.s.trust_env = False
        self.c = client or BinanceFutures()
        self.smap = SymbolMap(self.c)
        self.offset: Optional[int] = None
        self._send = send or self._tg_send
        self.trade_client = None            # exchange client for /taikhoan etc. (lazy, from ALTSCAN_TRADE)

    def _api(self, method: str, http_timeout: float = 15, **params):
        r = self.s.post(f"https://api.telegram.org/bot{self.token}/{method}", json=params, timeout=http_timeout)
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('description', '')[:120]}")
        return j["result"]

    def _tg_send(self, chat: str, text: str) -> None:
        self._api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True)

    def handle(self, upd: dict) -> Optional[str]:
        """Answer one update; returns the reply text (None if ignored)."""
        m = upd.get("message") or upd.get("channel_post") or {}
        chat = str((m.get("chat") or {}).get("id", ""))
        text = m.get("text") or ""
        if chat != self.chat_id or not text:
            return None
        if time.time() - float(m.get("date") or 0) > 600:          # stale backlog after a restart
            return None
        if re.match(r"^/(help|start)\b", text.strip(), re.I):
            out = HELP
        elif SEASON_RE.match(text.strip()):
            out = _season_msg(self.db_path) or "Chưa có dữ liệu mùa — đợi vòng quét kế tiếp (≤ 15 phút)."
        elif ACCOUNT_RE.match(text.strip()):
            m2 = ACCOUNT_RE.match(text.strip())
            try:
                out = self.account_cmd(m2.group(1).lower(), m2.group(2).strip())
            except Exception as e:  # noqa: BLE001
                log.exception("account command failed")
                out = f"Lỗi lệnh tài khoản: {h(str(e)[:150])}"
        else:
            q = parse(text)
            if q is None:
                return None
            try:
                sym = self.smap.resolve(q.base)
                out = reply(self.c, self.smap, q, _last_signal(self.db_path, sym) if sym else None)
            except Exception as e:  # noqa: BLE001
                log.exception("chat reply failed")
                out = f"Lỗi khi tra {h(q.base)}: {h(str(e)[:150])}"
        self._send(chat, out)
        return out

    def account_cmd(self, cmd: str, arg: str, now=None) -> str:
        """Bot-account commands (altscan.account). Needs ALTSCAN_TRADE on for the exchange view."""
        import sqlite3

        import pandas as pd

        from altscan import account as A
        from altscan.executor import TradeCfg, from_env
        now = now or pd.Timestamp.now(tz="UTC")
        if cmd in ("chienluoc", "strategy", "sosanh", "compare"):
            db = sqlite3.connect(self.db_path, timeout=15)
            try:
                return A.fmt_strategy(db) if cmd in ("chienluoc", "strategy") else A.fmt_compare(db)
            finally:
                db.close()
        if self.trade_client is None:
            self.trade_client = from_env()
        c = self.trade_client
        if c is None:
            return "Bot giao dịch đang tắt (ALTSCAN_TRADE=off)."
        mode = ("demo" if c.demo else "live") if getattr(c, "venue", "binance") == "binance" else \
            f"{c.venue}-{'demo' if c.demo else 'live'}"
        db = sqlite3.connect(self.db_path, timeout=15)
        try:
            if cmd in ("taikhoan", "tk", "account"):
                return A.fmt_account(c, db, mode, now, TradeCfg())
            if cmd in ("baocao", "report"):
                day = A.vn_day(now - pd.Timedelta(days=1)) if arg.lower() in ("homqua", "hôm qua", "qua", "y") else None
                return A.fmt_report(c, db, mode, now, day)
            if cmd in ("lenh", "lichsu", "history"):
                n = int(arg) if arg.isdigit() else 10
                return A.fmt_trades(A.trades(db, mode), min(n, 40))
            if cmd in ("thang", "win"):
                return A.fmt_trades(A.trades(db, mode), 15, "win")
            if cmd in ("thua", "loss"):
                return A.fmt_trades(A.trades(db, mode), 15, "loss")
            if cmd in ("danhgia", "review"):
                return A.fmt_review(c, db, mode, now, TradeCfg())
            if cmd in ("dung", "pause"):
                A.pause(db, "user tạm dừng qua Telegram")
                return "⏸ Đã tạm dừng vào lệnh mới. Lệnh đang mở vẫn giữ TP/SL trên sàn. /chaytiep để chạy lại."
            if cmd in ("chaytiep", "resume"):
                was = A.paused(db)
                A.resume(db, now)
                return ("▶️ Bot chạy lại từ vòng quét kế tiếp (≤ 15 phút); chuỗi ngày thua tính lại từ hôm nay."
                        if was else "Bot đang chạy, không cần /chaytiep.")
            return HELP
        finally:
            db.close()

    def poll_once(self, timeout: int = 50) -> int:
        params = {"timeout": timeout, "allowed_updates": ["message", "channel_post"]}
        if self.offset is not None:
            params["offset"] = self.offset
        ups = self._api("getUpdates", http_timeout=timeout + 10, **params)
        for u in ups:
            self.offset = int(u["update_id"]) + 1
            try:
                self.handle(u)
            except Exception:  # noqa: BLE001
                log.exception("chat update failed")
        return len(ups)

    def run_forever(self) -> None:
        backoff = 5
        while True:
            try:
                self.poll_once()
                backoff = 5
            except Exception as e:  # noqa: BLE001 — never kill the scanner; token never logged
                log.warning("chat poll error: %s", str(e).replace(self.token, "<TOKEN>")[:200])
                time.sleep(backoff)
                backoff = min(backoff * 2, 300)


def start(db_path: Path) -> Optional[threading.Thread]:
    """Start the chat loop in a daemon thread if Telegram is configured; returns the thread or None."""
    from notify.telegram import _ensure_env_loaded
    _ensure_env_loaded()
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return None
    loop = ChatLoop(token, chat, db_path)
    th = threading.Thread(target=loop.run_forever, name="altscan-chat", daemon=True)
    th.start()
    log.info("chat commands ON (send a coin to the bot)")
    return th


if __name__ == "__main__":
    q = parse(" ".join(sys.argv[1:]))
    if q is None:
        print("usage: python -m altscan.chatcmd APE [0.0456] [short]")
        raise SystemExit(2)
    c = BinanceFutures()
    print(reply(c, SymbolMap(c), q))
