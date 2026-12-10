"""
Altcoin scanner → Telegram.

    PYTHONPATH=. .venv/bin/python -m altscan.run --once --dry-run           # one scan, print messages
    PYTHONPATH=. .venv/bin/python -m altscan.run --once --dry-run --top 30  # + console table
    PYTHONPATH=. .venv/bin/python -m altscan.run                            # loop every 15 min, send

Each cycle (10 s after every 15m close): scan ~300 coins → HOT alerts (score.hot_kind, cooldown
per coin) → update outcomes of past alerts → digest every 4h → daily report at 08:00 VN.
Every alert is stored in SQLite (data/altscan/altscan.db) with sent=0 in dry-run.

Env: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (or ALTSCAN_TELEGRAM_CHAT_ID to use another chat),
ALTSCAN_DATA_DIR (default data/altscan).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import List, Optional

import pandas as pd

from altscan.alerts import (format_daily, format_digest, format_fade, format_hot, hot_header, market_regime,
                            stop_level)
from altscan.config import CFG, DATA_DIR, Config
from altscan.scan import UniverseCache, print_table, run_scan
from altscan.seasons import SeasonCache, allowed, format_season, season_tag
from altscan.macro import MacroCache
from altscan.screener import (McapCache, add_mcap, add_positioning, bt_hot_events, fade_mask, levels, long_gate,
                               squeeze_mask)
from altscan.score import fast_mask, hot_kind
from altscan.store import Store, stats
from altscan.tracker import update_all
from altscan.watchdog import check as watchdog_check, tx_summary
from botdown.swing_common import deliver, h, now_vn, split_messages
from data_loaders.binance_futures import BinanceBlocked, BinanceFutures

log = logging.getLogger("altscan")


def _send_fn(dry_run: bool):
    if dry_run:
        return lambda m: (True, None)
    if os.environ.get("ALTSCAN_TELEGRAM_CHAT_ID"):
        os.environ["TELEGRAM_CHAT_ID"] = os.environ["ALTSCAN_TELEGRAM_CHAT_ID"]
    from notify.telegram import send_message
    return send_message


_MCAP = McapCache()
_SEASON = SeasonCache()
_MACRO = MacroCache()


def cycle(client: BinanceFutures, store: Store, cfg: Config, cache: UniverseCache, dry_run: bool,
          top: int = 0, force_digest: bool = False, force_daily: bool = False,
          symbols: Optional[List[str]] = None, mcap: Optional[McapCache] = None, executor=None,
          shadow_executor=None) -> dict:
    send = _send_fn(dry_run)
    res = run_scan(client, cfg, cache, symbols)
    t = res.table
    mcap = mcap or _MCAP
    _MCAP.ttl = cfg.mcap_refresh_h * 3600
    t = add_mcap(t, mcap.get(t["close"].astype(float).to_dict()))
    now = res.started
    log.info("scan %d coins in %.0fs (%d req, %d errors)", len(t), res.seconds, client.requests, len(res.errors))
    if top:
        print_table(t, top)

    btc = res.btc.iloc[-1]
    btc_note = None
    if pd.notna(btc.get("chg_4h")) and btc["chg_4h"] <= cfg.btc_dump_4h_pct:
        btc_note = f"BTC đang giảm {btc['chg_4h']:.1f}% trong 4h"

    # ---------------------------------------------------------------- HOT alerts
    # shadow kinds: logged + tracked, never alerted, never block real alerts.
    # F = 15m trigger, D = short D / Q = long ép short (when their mode is "shadow"), L = long HOT rejected by the gate
    # DO / QO = the OLD short D / long Q selection (HOT scored with OI, every scan): logged + traded on the demo
    # account only (ALTSCAN_SHADOW_TRADE), never alerted, so the two selections can be compared on real fills.
    shadow = ("DO", "QO") + tuple(k for k, mode in (("F", cfg.fast_mode), ("D", cfg.fade_mode), ("Q", cfg.sq_mode),
                                     ("L", "shadow" if cfg.long_gate else "off")) if mode == "shadow")
    # ---------------------------------------------------------------- four seasons (daily, BTC SMA50/200)
    season = _SEASON.get(client, t, now, store) if (cfg.season_filter != "off" or cfg.sq_btc_sma50) else None
    macro = _MACRO.get(client, now, store) if cfg.fade_usdtd_30d_min is not None else None
    usdtd30 = macro.usdtd_30d if macro is not None else None
    btc_vs50 = (season.btc / season.sma50 - 1) * 100 if season is not None and season.sma50 else None
    btc_up = None if btc_vs50 is None else btc_vs50 > 0
    long_ok = allowed(season, 1, cfg)
    if cfg.season_filter == "block":
        shadow = shadow + ("SL", "SR")
    if season is not None and cfg.season_alert_change:
        prev = store.get("season_last")
        if prev != season.season:
            if prev is not None:   # first run only records the season
                deliver([format_season(season, cfg, title=f"Đổi mùa {prev} → {season.season}")], send, dry_run)
            store.set("season_last", season.season)
    kinds = hot_kind(t, replace(cfg, hot_fast=None) if "F" in shadow else cfg)
    long_hot = hot_kind(t, replace(cfg, hot_fast=None)) != ""
    reg = market_regime(t)
    # short D / long Q exactly as backtested: first backtest-style HOT (closed 1h bar, no OI) per coin per 6h
    bt_hot = bt_hot_events(t, store, cfg)
    main_tier = t["tier"] != "small" if "tier" in t else pd.Series(True, index=t.index)
    alt7d_bt = float(t.loc[main_tier, "chg168_bt"].median()) if "chg168_bt" in t else reg["alt7d"]
    # long/short ratios only for HOT candidates (3 requests each)
    t = add_positioning(client, t, list(t.index[(kinds != "") | long_hot | bt_hot]))
    fade = fade_mask(t, bt_hot, alt7d_bt, cfg, usdtd30)
    squeeze = squeeze_mask(t, bt_hot, alt7d_bt, btc_up, cfg)
    fade_old = fade_mask(t, long_hot, reg["alt7d"], cfg, usdtd30)        # old selection (10/12 03:26–12:00 VN)
    squeeze_old = squeeze_mask(t, long_hot, reg["alt7d"], btc_up, cfg)
    gate = long_gate(t, cfg)
    cand = t[(kinds != "").to_numpy()].assign(kind=kinds[kinds != ""]).sort_values("X", ascending=False)
    cand = cand[~(fade | squeeze).reindex(cand.index).fillna(False).to_numpy()]   # D / Q win over long HOT
    rejected = cand[~gate.reindex(cand.index).fillna(False).to_numpy()]
    cand = cand[gate.reindex(cand.index).fillna(False).to_numpy()]
    blocks, ids, to_trade = [], [], []
    real_kinds = tuple(k for k in ("B", "X", "A", "C", "F", "R", "D", "Q") if k not in shadow)
    track = stats(store.signals_df().pipe(lambda d: d[d["kind"].isin(real_kinds)] if len(d) else d))
    n_season_blk = 0
    for sym, r in cand.iterrows():
        if not long_ok:   # ngược mùa → shadow "SL" (tracked, not sent, not traded)
            last = store.last_alert(sym, kinds=("SL",))
            if last is None or now - last >= timedelta(hours=cfg.cooldown_h):
                _add(store, now, sym, r, "SL", levels(r, r["kind"], cfg), extra_tag=f"shadow mùa {season.season}")
                n_season_blk += 1
            continue
        last = store.last_alert(sym, exclude=shadow)
        if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
            continue
        lv = levels(r, r["kind"], cfg)
        ids.append(_add(store, now, sym, r, r["kind"], lv))
        if cfg.trade_long_hot:
            to_trade.append((ids[-1], sym, r["kind"], lv, _f(r.get("qv24")) or 0.0))
        blocks.append(format_hot(sym, r, r["kind"], btc_note, lv=lv, season=season_tag(season, 1)))
    for sym, r in rejected.iterrows():
        last = store.last_alert(sym, kinds=("L",))
        if last is None or now - last >= timedelta(hours=cfg.cooldown_h):
            _add(store, now, sym, r, "L", levels(r, "L", cfg), extra_tag="shadow")
    # "D" short / "Q" long: trade setups (no season block: the 2021-26 backtest has its own market filters)
    n_fade = n_sq = 0
    for kind, mask, mode in (("D", fade, cfg.fade_mode), ("Q", squeeze, cfg.sq_mode)):
        for sym, r in t[mask.to_numpy()].iterrows():
            last = store.last_alert(sym, kinds=("D", "Q"))
            if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
                continue
            lv = levels(r, kind, cfg)
            tag = ", ".join(x for x in ("shadow" if mode == "shadow" else "", _sm_tag(r, cfg) if kind == "D" else "") if x)
            sid = _add(store, now, sym, r, kind, lv, extra_tag=tag)
            if kind == "D":
                n_fade += 1
            else:
                n_sq += 1
            if mode == "alert":
                ids.append(sid)
                to_trade.append((sid, sym, kind, lv, _f(r.get("qv24")) or 0.0))
                blocks.append(format_fade(sym, r, lv, alt7d_bt, btc_note, kind=kind, usdtd_30d=usdtd30,
                                          btc_sma50=btc_vs50))
    store.set("strategy_state", json.dumps({
        "ts": f"{now_vn():%d/%m %H:%M}", "alt7d": round(float(alt7d_bt), 2), "usdtd_30d": usdtd30,
        "btc_vs50": None if btc_vs50 is None else round(btc_vs50, 2)}))
    to_shadow = []
    for kind, base, mask in (("DO", "D", fade_old), ("QO", "Q", squeeze_old)):
        for sym, r in t[mask.to_numpy()].iterrows():
            last = store.last_alert(sym, kinds=("DO", "QO"))
            if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
                continue
            lv = levels(r, base, cfg)
            tag = "chiến lược cũ (demo)" + (", " + _sm_tag(r, cfg) if kind == "DO" else "")
            sid = _add(store, now, sym, r, kind, lv, extra_tag=tag)
            to_shadow.append((sid, sym, kind, lv, _f(r.get("qv24")) or 0.0))
    if blocks:
        ok = deliver(split_messages(blocks, hot_header(len(blocks), track)), send, dry_run)
        if ok and not dry_run:
            store.mark_sent(ids)
    n_hot = len(blocks)
    # ---------------------------------------------------------------- auto-trading (ALTSCAN_TRADE=demo|live)
    if executor is not None:
        lines = executor.manage(now)
        for sid, sym, kind, lv, qv in to_trade:
            lines.append(executor.open(sid, sym, kind, lv, qv, now))
        for ln in lines:
            log.info("trade: %s", ln)
        if lines:
            deliver([f"🤖 <b>Bot lệnh ({executor.mode})</b>\n" + "\n".join(h(x) for x in lines)], send, dry_run)
    if shadow_executor is not None:            # old strategy on the demo account: log only, no Telegram per trade
        lines = shadow_executor.manage(now)
        for sid, sym, kind, lv, qv in to_shadow:
            lines.append(shadow_executor.open(sid, sym, kind, lv, qv, now))
        for ln in lines:
            log.info("demo trade (cũ): %s", ln)
    n_shadow = 0
    if shadow and cfg.hot_fast is not None:
        for sym, r in t[fast_mask(t, cfg).to_numpy()].iterrows():
            last = store.last_alert(sym, kinds=shadow)
            if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
                continue
            store.add_signal(
                ts=now, symbol=sym, kind="F", a=r["A"], b=r["B"], c=r["C"], x=r["X"], price=float(r["close"]),
                stop=float(stop_level(r)), chg_24h=_f(r["chg_24h"]), vol_x=_f(r.get("vol_x15")),
                oi_chg_4h=_f(r["oi_chg_4h"]), oi_chg_24h=_f(r["oi_chg_24h"]), funding=_f(r["funding"]),
                tags=", ".join(x for x in (r["tags"], "shadow") if x), sectors=r["sectors"], sent=0)
            n_shadow += 1
    log.info("HOT %d sent (%d long candidates, %d rejected by gate), 15m shadow %d, short D %d, long Q %d "
             "(bt HOT %d, alt7d %.1f%%, USDT.D 30d %s, BTC vs SMA50 %s), season %s blocked %d", n_hot, len(cand), len(rejected),
             n_shadow, n_fade, n_sq, int(bt_hot.sum()), alt7d_bt, usdtd30, None if btc_vs50 is None else round(btc_vs50, 1),
             season.season if season else "-", n_season_blk)

    # ---------------------------------------------------------------- outcomes
    n_upd = update_all(store, res.klines, cfg, fetch=lambda s: client.klines(s, "1h", 100), now=now)
    store.save_scan(now, t)

    # ---------------------------------------------------------------- cost / safety watchdog
    for m in watchdog_check(store, cfg, now):
        deliver([m], send, dry_run)

    # ---------------------------------------------------------------- digest every N hours (VN clock)
    vn = now_vn()
    slot = f"{vn:%Y-%m-%d}/{vn.hour // cfg.digest_every_h}"
    if force_digest or store.get("last_digest") != slot:
        sig = _real(store.signals_df(since=now - timedelta(hours=cfg.digest_every_h)), shadow)
        blocks = format_digest(t, btc, cfg, hot_last=len(sig), track=stats(_real(store.signals_df(), shadow)))
        deliver(split_messages(blocks), send, dry_run)
        if not force_digest:
            store.set("last_digest", slot)

    # ---------------------------------------------------------------- daily report
    today = f"{vn:%Y-%m-%d}"
    if force_daily or (vn.hour >= cfg.daily_report_hour_vn and store.get("last_daily") != today):
        if store.get("last_daily") is not None or force_daily:  # skip on the very first run
            deliver(format_daily(store.signals_df(), cfg, since=now - timedelta(hours=24), shadow_kinds=shadow),
                    send, dry_run)
            if season is not None:
                deliver([format_season(season, cfg)], send, dry_run)
            rep = executor.daily_report(now) if executor is not None else None
            if rep:
                deliver([rep], send, dry_run)          # HTML, dynamic text escaped in altscan.account
            if shadow_executor is not None:
                from altscan.account import fmt_compare
                deliver([fmt_compare(store.db)], send, dry_run)
        store.set("last_daily", today)

    if season is not None:
        store.set("season_msg", format_season(season, cfg))
    return {"coins": len(t), "hot": n_hot, "shadow": n_shadow, "fade": n_fade, "squeeze": n_sq, "tracked": n_upd,
            "season": season.season if season else None, "season_blocked": n_season_blk,
            "seconds": res.seconds}


def _add(store: Store, now, sym: str, r: pd.Series, kind: str, lv, extra_tag: str = "") -> int:
    return store.add_signal(
        ts=now, symbol=sym, kind=kind, a=r["A"], b=r["B"], c=r["C"], x=r["X"], price=float(r["close"]),
        stop=float(lv.sl), target=float(lv.tp), hold_h=int(lv.hold_h), chg_24h=_f(r["chg_24h"]),
        vol_x=_f(r["vol_x"]), oi_chg_4h=_f(r["oi_chg_4h"]), oi_chg_24h=_f(r["oi_chg_24h"]),
        funding=_f(r["funding"]), oi_mcap=_f(r.get("oi_mcap")), ls_acc=_f(r.get("ls_acc")),
        top_acc=_f(r.get("top_acc")), taker_1h=_f(r.get("taker_1h")), tags=", ".join(x for x in (r["tags"], extra_tag) if x),
        sectors=r["sectors"], sent=0)


def _sm_tag(r: pd.Series, cfg) -> str:
    """Smart-money filter verdict, logged only (see screener.smart_ok)."""
    from altscan.screener import smart_ok
    ok = smart_ok(r, cfg)
    return "SM ?" if ok is None else ("SM ✓" if ok else "SM ✗")


def _real(df: pd.DataFrame, shadow: tuple) -> pd.DataFrame:
    """Signals that were (or would be) alerted, i.e. without shadow kinds."""
    return df[~df["kind"].isin(shadow)] if len(df) and shadow else df


def _f(x) -> Optional[float]:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def print_stats(store: Store) -> None:
    df = store.signals_df()
    if df.empty:
        print("no signals yet")
        return
    days = max((df["ts"].max() - df["ts"].min()).total_seconds() / 86400, 1 / 24)
    print(f"signals: {len(df)} ({len(df) / days:.1f}/day) from {df['ts'].min():%Y-%m-%d %H:%M} "
          f"to {df['ts'].max():%Y-%m-%d %H:%M} UTC · sent {int(df['sent'].sum())}")
    print(df.groupby("kind")["outcome"].value_counts().unstack(fill_value=0).to_string())
    print("overall:", {k: round(v, 1) for k, v in stats(df).items()})
    month, gb = tx_summary(store)
    if month:
        print(f"outbound traffic {month}: {gb:.2f} GB · first run {store.get('first_run')}")
    cols = ["ts", "symbol", "kind", "x", "b", "price", "outcome", "max_up", "max_dn", "ret_24h"]
    print(df.sort_values("ts").tail(20)[cols].to_string(index=False))


def next_run(now: float, minutes=(0, 15, 30, 45), second: int = 10) -> float:
    """Epoch seconds of the next slot: `second` s after each 15m candle close."""
    t = pd.Timestamp(now, unit="s", tz="UTC").floor("min")
    for add in range(0, 61):
        c = t + pd.Timedelta(minutes=add, seconds=second)
        if c.minute in minutes and c.timestamp() > now + 1:
            return c.timestamp()
    return now + 900


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true", help="one cycle then exit")
    ap.add_argument("--dry-run", action="store_true", help="print Telegram messages instead of sending")
    ap.add_argument("--top", type=int, default=0, help="print the top-N table to the console")
    ap.add_argument("--digest", action="store_true", help="force a digest this cycle")
    ap.add_argument("--daily", action="store_true", help="force the daily report this cycle")
    ap.add_argument("--symbols", help="comma list to restrict the universe (debug)")
    ap.add_argument("--db", default=str(DATA_DIR / "altscan.db"))
    ap.add_argument("--stats", action="store_true", help="print alert counts and outcomes from the DB, then exit")
    ap.add_argument("--no-chat", action="store_true", help="don't answer coin checks sent to the Telegram bot")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)

    store = Store(Path(a.db))
    if a.stats:
        print_stats(store)
        store.close()
        return 0
    client = BinanceFutures()
    cache = UniverseCache()
    from altscan.executor import Executor, from_env
    um = from_env()
    executor = Executor(um, store) if um is not None else None
    if executor:
        log.info("auto-trading ON (%s)", executor.mode)
    sm = from_env("ALTSCAN_SHADOW_TRADE")
    shadow_executor = Executor(sm, store, pause_guard=False) if sm is not None else None
    if shadow_executor is not None and executor is not None and shadow_executor.mode == executor.mode:
        log.error("ALTSCAN_SHADOW_TRADE must be a different account than ALTSCAN_TRADE → shadow off")
        shadow_executor = None
    if shadow_executor:
        log.info("old strategy on %s (comparison)", shadow_executor.mode)
    if not (a.dry_run or a.once or a.no_chat):
        from altscan import chatcmd
        chatcmd.start(Path(a.db))
    syms = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else None
    fails, last_err = 0, ""
    try:
        while True:
            try:
                out = cycle(client, store, CFG, cache, a.dry_run, a.top, a.digest, a.daily, syms, executor=executor,
                            shadow_executor=shadow_executor)
                log.info("cycle ok %s", out)
                fails = 0
            except BinanceBlocked as e:
                fails, last_err = fails + 1, str(e)
                log.error("Binance blocked this IP: %s", e)
                if a.once:
                    return 2
            except Exception as e:  # noqa: BLE001 — keep the loop alive
                fails, last_err = fails + 1, str(e)
                log.exception("cycle failed: %s", e)
                if a.once:
                    return 1
            if fails == 3 and not a.dry_run:
                _send_fn(False)(f"⚠️ <b>altscan</b> lỗi 3 lần liên tiếp: <code>{h(last_err[:300])}</code>")
            if a.once:
                return 0
            a.digest = a.daily = False
            time.sleep(max(5.0, next_run(time.time()) - time.time()))
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
