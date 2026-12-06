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
import logging
import os
import sys
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import List, Optional

import pandas as pd

from altscan.alerts import format_daily, format_digest, format_hot, hot_header, market_regime, stop_level
from altscan.config import CFG, DATA_DIR, Config
from altscan.scan import UniverseCache, print_table, run_scan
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


def cycle(client: BinanceFutures, store: Store, cfg: Config, cache: UniverseCache, dry_run: bool,
          top: int = 0, force_digest: bool = False, force_daily: bool = False,
          symbols: Optional[List[str]] = None) -> dict:
    send = _send_fn(dry_run)
    res = run_scan(client, cfg, cache, symbols)
    t = res.table
    now = res.started
    log.info("scan %d coins in %.0fs (%d req, %d errors)", len(t), res.seconds, client.requests, len(res.errors))
    if top:
        print_table(t, top)

    btc = res.btc.iloc[-1]
    btc_note = None
    if pd.notna(btc.get("chg_4h")) and btc["chg_4h"] <= cfg.btc_dump_4h_pct:
        btc_note = f"BTC đang giảm {btc['chg_4h']:.1f}% trong 4h"

    # ---------------------------------------------------------------- HOT alerts
    # 15m trigger in shadow mode: logged + tracked, never alerted, never blocks real alerts
    shadow = tuple(k for k, mode in (("F", cfg.fast_mode), ("R", cfg.fade_mode)) if mode == "shadow")
    kinds = hot_kind(t, replace(cfg, hot_fast=None) if shadow else cfg)
    cand = t[kinds != ""].assign(kind=kinds[kinds != ""]).sort_values("X", ascending=False)
    blocks, ids = [], []
    track = stats(_real(store.signals_df(), shadow))
    for sym, r in cand.iterrows():
        last = store.last_alert(sym, exclude=shadow)
        if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
            continue
        sid = store.add_signal(
            ts=now, symbol=sym, kind=r["kind"], a=r["A"], b=r["B"], c=r["C"], x=r["X"], price=float(r["close"]),
            stop=float(stop_level(r)), chg_24h=_f(r["chg_24h"]), vol_x=_f(r["vol_x"]), oi_chg_4h=_f(r["oi_chg_4h"]),
            oi_chg_24h=_f(r["oi_chg_24h"]), funding=_f(r["funding"]), tags=r["tags"], sectors=r["sectors"], sent=0)
        ids.append(sid)
        blocks.append(format_hot(sym, r, r["kind"], btc_note))
    if blocks:
        ok = deliver(split_messages(blocks, hot_header(len(blocks), track)), send, dry_run)
        if ok and not dry_run:
            store.mark_sent(ids)
    n_hot = len(blocks)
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
    # "R" fade: long-HOT coins while the alt market is weak → short candidate (shadow by default)
    n_fade = 0
    reg = market_regime(t)
    if cfg.fade_mode != "off" and reg["alt7d"] < cfg.fade_alt7d_max:
        long_hot = hot_kind(t, replace(cfg, hot_fast=None))
        for sym, r in t[(long_hot != "").to_numpy()].iterrows():
            last = store.last_alert(sym, kinds=("R",))
            if last is not None and now - last < timedelta(hours=cfg.cooldown_h):
                continue
            stop = float(r["close"]) * (1 + cfg.fade_sl_pct / 100)
            store.add_signal(
                ts=now, symbol=sym, kind="R", a=r["A"], b=r["B"], c=r["C"], x=r["X"], price=float(r["close"]),
                stop=stop, chg_24h=_f(r["chg_24h"]), vol_x=_f(r["vol_x"]), oi_chg_4h=_f(r["oi_chg_4h"]),
                oi_chg_24h=_f(r["oi_chg_24h"]), funding=_f(r["funding"]),
                tags=", ".join(x for x in (r["tags"], "shadow" if cfg.fade_mode == "shadow" else "") if x),
                sectors=r["sectors"], sent=0)
            n_fade += 1
    log.info("HOT %d new (%d candidates before cooldown), 15m shadow %d, fade %d (alt7d %.1f%%)",
             n_hot, len(cand), n_shadow, n_fade, reg["alt7d"])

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
        store.set("last_daily", today)

    return {"coins": len(t), "hot": n_hot, "shadow": n_shadow, "fade": n_fade, "tracked": n_upd,
            "seconds": res.seconds}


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
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)

    store = Store(Path(a.db))
    if a.stats:
        print_stats(store)
        store.close()
        return 0
    client = BinanceFutures()
    cache = UniverseCache()
    syms = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else None
    fails, last_err = 0, ""
    try:
        while True:
            try:
                out = cycle(client, store, CFG, cache, a.dry_run, a.top, a.digest, a.daily, syms)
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
