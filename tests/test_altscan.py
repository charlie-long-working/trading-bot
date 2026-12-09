"""Offline tests for altscan (synthetic klines, no network)."""

import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pandas as pd

from altscan.alerts import format_daily, format_digest, format_hot
from altscan.calibrate import outcomes
from altscan.config import CFG
from altscan.features import add_btc_context, hourly_features, snapshot_rs_rank
from altscan.score import hot_kind, score_frame
from altscan.store import Store
from altscan.tracker import evaluate
from altscan.universe import build_universe

T0 = pd.Timestamp("2026-11-01", tz="UTC")


def klines(close, vol=None, spread=0.004) -> pd.DataFrame:
    close = np.asarray(close, float)
    n = len(close)
    vol = np.full(n, 1e6) if vol is None else np.asarray(vol, float)
    open_ = np.r_[close[0], close[:-1]]
    t = pd.date_range(T0, periods=n, freq="h")
    return pd.DataFrame({
        "open_time": t, "open": open_, "high": np.maximum(open_, close) * (1 + spread),
        "low": np.minimum(open_, close) * (1 - spread), "close": close, "volume": vol / close,
        "quote_volume": vol, "close_time": t + pd.Timedelta(hours=1),
    })


def oi_frame(values) -> pd.DataFrame:
    values = np.asarray(values, float)
    t = pd.date_range(T0 + pd.Timedelta(hours=1), periods=len(values), freq="h")
    return pd.DataFrame({"ts": t, "oi": values, "oi_value": values})


def flat_noise(n, seed=0, level=1.0, sd=0.003):
    """Random walk with small steps (no trend)."""
    rng = np.random.default_rng(seed)
    return level * np.exp(np.cumsum(rng.normal(0, sd, n)))


def end_of(kl):
    return kl["close_time"].iloc[-1]


class FeatureTests(unittest.TestCase):
    def test_breakout_features_on_spike(self):
        n = 400
        close = flat_noise(n, seed=1)
        close[-1] = close[-2] * 1.12           # last bar jumps above the 72h high
        vol = np.full(n, 1e6)
        vol[-1] = 6e6
        kl = klines(close, vol)
        oi = oi_frame(np.r_[np.full(n - 4, 1000.0), [1020, 1040, 1060, 1100]])
        f = hourly_features(kl, oi, 0.0001, now=end_of(kl))
        last = f.iloc[-1]
        self.assertTrue(last["closed"])
        self.assertTrue(last["brk72"])
        self.assertGreater(last["vol_x"], 5)
        self.assertGreater(last["oi_chg_4h"], 5)
        self.assertAlmostEqual(last["chg_1h"], 12.0, places=1)

    def test_no_lookahead_in_4h_and_oi(self):
        kl = klines(flat_noise(300, seed=2))
        now = kl["open_time"].iloc[-1] + pd.Timedelta(minutes=20)   # last bar still forming
        oi = oi_frame(np.linspace(1000, 1300, 300))
        f = hourly_features(kl, oi, None, now=now)
        self.assertFalse(f["closed"].iloc[-1])
        self.assertEqual(f["avail"].iloc[-1], now)
        # the OI point stamped at the forming bar's close (in the future) must not be used
        expected = (oi["oi"].iloc[-2] / oi["oi"].iloc[-3] - 1) * 100
        self.assertAlmostEqual(f["oi_chg_1h"].iloc[-1], expected, places=6)
        # 4h indicators come from a 4h bar that had closed by `now`
        self.assertTrue(np.isfinite(f["rsi_4h"].iloc[-1]))

    def test_zero_oi_gives_nan_not_inf(self):
        kl = klines(flat_noise(300, seed=3))
        vals = np.r_[np.zeros(50), np.linspace(1000, 1200, 250)]
        f = hourly_features(kl, oi_frame(vals), 0.0, now=end_of(kl))
        self.assertFalse(np.isinf(f[["oi_chg_1h", "oi_chg_4h", "oi_chg_24h"]].to_numpy(float)).any())
        self.assertTrue(np.isnan(f["oi_chg_24h"].iloc[60]))           # base still zero 24h earlier
        self.assertTrue(np.isfinite(f["oi_chg_24h"].iloc[-1]))

    def test_rs_rank_orders_symbols(self):
        rows = pd.DataFrame({"rs_24h": [5, 1, -3], "rs_72h": [10, 0, -5], "rs_168h": [20, 2, -1]},
                            index=["A", "B", "C"])
        r = snapshot_rs_rank(rows)
        self.assertGreater(r["A"], r["B"])
        self.assertGreater(r["B"], r["C"])


class ScoreTests(unittest.TestCase):
    def _row(self, **kw):
        base = dict(close=1.0, chg_1h=0, chg_4h=0, chg_24h=0, chg_72h=0, chg_168h=0, vol_x=1, vol24_ratio=1,
                    brk72=False, brk168=False, dist_hi72=-10, close_pos=0.5, range7d=40, ema20_4h=1, ema50_4h=1,
                    rsi_4h=50, atr_4h=0.05, bbw_pct=0.5, oi_chg_1h=0, oi_chg_4h=0, oi_chg_24h=0, funding=0.0001,
                    rs_24h=0, rs_72h=0, rs_168h=0, rs_rank=0.5)
        base.update(kw)
        return pd.DataFrame([base], index=["XUSDT"])

    def test_breakout_scores_high_and_fires(self):
        r = score_frame(self._row(brk72=True, brk168=True, vol_x=5, oi_chg_4h=9, close_pos=0.95, chg_24h=12))
        self.assertGreaterEqual(r["B"].iloc[0], 95)
        self.assertEqual(hot_kind(r, CFG).iloc[0], "B")

    def test_breakout_after_big_run_is_not_hot_b(self):
        r = score_frame(self._row(brk72=True, brk168=True, vol_x=5, oi_chg_4h=9, close_pos=0.95, chg_24h=45))
        self.assertIn("đã chạy", r["tags"].iloc[0])
        self.assertNotEqual(hot_kind(r, CFG).iloc[0], "B")

    def test_accumulation_needs_flat_price(self):
        acc = dict(bbw_pct=0.05, oi_chg_24h=30, vol24_ratio=2.5, funding=-0.0004, range7d=8)
        flat = score_frame(self._row(chg_24h=1, **acc))["A"].iloc[0]
        moved = score_frame(self._row(chg_24h=20, **acc))["A"].iloc[0]
        self.assertGreaterEqual(flat, 95)
        self.assertLess(moved, flat * 0.4)

    def test_quiet_coin_scores_low(self):
        r = score_frame(self._row())
        self.assertLess(r["X"].iloc[0], 30)
        self.assertEqual(hot_kind(r, CFG).iloc[0], "")


class OutcomeTests(unittest.TestCase):
    def test_tracker_matches_calibrate(self):
        close = np.r_[100, np.linspace(101, 125, 80)]
        kl = klines(close, spread=0.0)
        o = outcomes(kl["high"].to_numpy(), kl["low"].to_numpy(), kl["close"].to_numpy(), 72, 20, 10)
        self.assertEqual(o["win"].iloc[0], 1.0)
        bars = kl.set_index("open_time").iloc[1:]
        ev = evaluate(100.0, bars, 72, 20, 10)
        self.assertEqual(ev["outcome"], "win")
        self.assertEqual(ev["done"], 1)

    def test_same_bar_touch_is_loss(self):
        bars = pd.DataFrame({"high": [125.0], "low": [85.0], "close": [100.0]},
                            index=pd.date_range(T0, periods=1, freq="h"))
        self.assertEqual(evaluate(100.0, bars, 72, 20, 10)["outcome"], "loss")

    def test_open_until_horizon(self):
        bars = pd.DataFrame({"high": [101.0] * 10, "low": [99.0] * 10, "close": [100.0] * 10},
                            index=pd.date_range(T0, periods=10, freq="h"))
        ev = evaluate(100.0, bars, 72, 20, 10)
        self.assertEqual((ev["outcome"], ev["done"]), ("open", 0))


class UniverseTests(unittest.TestCase):
    def test_filters(self):
        old = 1_600_000_000_000
        now = 1_800_000_000_000

        def s(sym, base, **kw):
            d = dict(symbol=sym, baseAsset=base, quoteAsset="USDT", contractType="PERPETUAL", status="TRADING",
                     underlyingType="COIN", onboardDate=old, underlyingSubType=["Crypto", "AI"])
            d.update(kw)
            return d
        info = {"symbols": [
            s("SOLUSDT", "SOL"), s("BTCUSDT", "BTC"), s("USDCUSDT", "USDC"), s("TSLAUSDT", "TSLA", underlyingType="EQUITY"),
            s("NEWUSDT", "NEW", onboardDate=now - 3 * 86_400_000), s("DEADUSDT", "DEAD", status="SETTLING"),
            s("1000PEPEUSDT", "1000PEPE"), s("THINUSDT", "THIN"),
        ]}
        tickers = [{"symbol": x["symbol"], "quoteVolume": "5000000"} for x in info["symbols"]]
        tickers[-1]["quoteVolume"] = "1000"
        u = build_universe(info, tickers, CFG, now_ms=now)
        tiers = {c.symbol: c.tier for c in u}
        self.assertEqual(tiers, {"1000PEPEUSDT": "main", "SOLUSDT": "main", "THINUSDT": "small"})
        self.assertEqual(u[0].sectors, ["AI"])
        from dataclasses import replace
        u2 = build_universe(info, tickers, replace(CFG, small_tier=False), now_ms=now)
        self.assertEqual(sorted(c.symbol for c in u2), ["1000PEPEUSDT", "SOLUSDT"])


class _Strict(HTMLParser):
    ALLOWED = {"b", "i", "code", "a"}

    def __init__(self):
        super().__init__()
        self.stack = []

    def handle_starttag(self, tag, attrs):
        assert tag in self.ALLOWED, tag
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack and self.stack.pop() == tag, tag


def assert_html(msg):
    p = _Strict()
    p.feed(msg)
    p.close()
    assert not p.stack, p.stack


class MessageAndStoreTests(unittest.TestCase):
    def _table(self):
        n = 400
        btc = hourly_features(klines(flat_noise(n, seed=9, level=90000)), now=end_of(klines(flat_noise(n))))
        rows = {}
        for i, sym in enumerate(["AUSDT", "B<&>USDT", "CUSDT"]):
            kl = klines(flat_noise(n, seed=i))
            f = add_btc_context(hourly_features(kl, oi_frame(np.linspace(1000, 1200, n)), 0.0002, now=end_of(kl)), btc)
            rows[sym] = f.iloc[-1]
        t = pd.DataFrame(rows).T
        t["rs_rank"] = snapshot_rs_rank(t)
        t = score_frame(t.astype({c: float for c in t.columns if c not in ("closed", "avail", "brk72", "brk168")}))
        t["sectors"] = ["AI", "Meme<x>", ""]
        t.loc["B<&>USDT", "tags"] = "funding <nóng>"
        return t, btc.iloc[-1]

    def test_messages_are_valid_html(self):
        t, btc = self._table()
        assert_html(format_hot("B<&>USDT", t.loc["B<&>USDT"], "B", "BTC <dump>"))
        for b in format_digest(t, btc, CFG, hot_last=2):
            assert_html(b)

    def test_store_roundtrip_cooldown_and_daily(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "a.db")
            now = pd.Timestamp("2026-12-01 10:16", tz="UTC")
            sid = st.add_signal(ts=now, symbol="AUSDT", kind="B", a=1, b=90, c=50, x=72, price=1.0, stop=0.9,
                                chg_24h=5, vol_x=4, oi_chg_4h=3, oi_chg_24h=10, funding=0.0001, tags="", sectors="AI", sent=0)
            self.assertEqual(st.last_alert("AUSDT"), now)
            st.update_outcome(sid, outcome="win", max_up=22.0, max_dn=-3.0, done=1, bars=30)
            st.set("last_digest", "x")
            self.assertEqual(st.get("last_digest"), "x")
            df = st.signals_df()
            self.assertEqual(df["outcome"].iloc[0], "win")
            for b in format_daily(df, CFG, since=now - pd.Timedelta(hours=24)):
                assert_html(b)
            st.close()



class WatchdogTests(unittest.TestCase):
    def test_tx_accumulates_across_reboot_and_month(self):
        from altscan.watchdog import accumulate_tx
        self.assertEqual(accumulate_tx("2026-12", 1000, None, None, 0), 0)          # baseline
        self.assertEqual(accumulate_tx("2026-12", 1500, "2026-12", 1000, 0), 500)
        self.assertEqual(accumulate_tx("2026-12", 200, "2026-12", 1500, 500), 700)   # reboot reset
        self.assertEqual(accumulate_tx("2027-01", 300, "2026-12", 200, 700), 100)    # new month

    def test_crossed_levels_alert_once(self):
        from altscan.watchdog import crossed
        self.assertEqual(crossed(60, (50, 200), []), [50])
        self.assertEqual(crossed(60, (50, 200), [50]), [])
        self.assertEqual(crossed(250, (50, 200), [50]), [200])

    def test_lifetime_reminder_schedule(self):
        from altscan.watchdog import lifetime_due
        self.assertIsNone(lifetime_due(40, 60, None))
        self.assertEqual(lifetime_due(55.2, 60, None), 55)
        self.assertIsNone(lifetime_due(57, 60, 55))
        self.assertEqual(lifetime_due(60.1, 60, 55), 60)
        self.assertIsNone(lifetime_due(62, 60, 60))
        self.assertEqual(lifetime_due(63, 60, 60), 63)

    def test_check_end_to_end(self):
        from altscan import watchdog
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "w.db")
            t0 = pd.Timestamp("2026-12-06 08:00", tz="UTC")
            counters = iter([10 * watchdog.GB, 11 * watchdog.GB, 70 * watchdog.GB, 71 * watchdog.GB])
            orig = watchdog.net_tx_bytes
            watchdog.net_tx_bytes = lambda: next(counters)
            try:
                self.assertEqual(watchdog.check(st, CFG, t0), [])                       # baseline
                self.assertEqual(watchdog.check(st, CFG, t0 + pd.Timedelta(hours=1)), [])
                m = watchdog.check(st, CFG, t0 + pd.Timedelta(hours=2))                 # +59 GB
                self.assertEqual(len(m), 1)
                self.assertIn("60 GB", m[0])
                assert_html(m[0])
                late = watchdog.check(st, CFG, t0 + pd.Timedelta(days=55, hours=3))     # reminder
                self.assertEqual(len(late), 1)
                self.assertIn("Destroy", late[0])
                assert_html(late[0])
            finally:
                watchdog.net_tx_bytes = orig
                st.close()



def klines15(close, vol=None, spread=0.002):
    kl = klines(close, vol, spread)
    t = pd.date_range(T0, periods=len(close), freq="15min")
    kl["open_time"], kl["close_time"] = t, t + pd.Timedelta(minutes=15)
    return kl


class FastTriggerTests(unittest.TestCase):
    def _frame(self, jump=1.08, vol_mult=8.0, oi_up=True):
        n = 400
        close = flat_noise(n, seed=4, sd=0.001)
        close[-1] = close[-2] * jump
        vol = np.full(n, 1e5)
        vol[-1] = 1e5 * vol_mult
        kl = klines15(close, vol)
        oi_vals = np.r_[np.full(n - 4, 1000.0), [1010, 1020, 1035, 1060]] if oi_up else np.full(n, 1000.0)
        oi = pd.DataFrame({"ts": kl["close_time"], "oi": oi_vals, "oi_value": oi_vals})
        return hourly_end(kl), kl, oi

    def test_fast_breakout_scores_high(self):
        from altscan.features import fast_features
        from altscan.score import score_fast
        now, kl, oi = self._frame()
        f = fast_features(kl, oi, now=now)
        f["F"] = score_fast(f)
        last = f.iloc[-1]
        self.assertTrue(last["closed"] and last["brk15_72h"])
        self.assertGreater(last["vol_x15"], 7)
        self.assertGreater(last["oi15_chg_1h"], 5)
        self.assertGreaterEqual(last["F"], 95)

    def test_fast_quiet_bar_scores_low(self):
        from altscan.features import fast_features
        from altscan.score import score_fast
        now, kl, oi = self._frame(jump=1.0, vol_mult=1.0, oi_up=False)
        f = fast_features(kl, oi, now=now)
        self.assertLess(score_fast(f.tail(1))[0], 30)

    def test_fast_rule_needs_context(self):
        row = pd.DataFrame([{"F": 95.0, "chg_24h": 10.0, "ctx_X": 20.0, "ctx_C": 30.0,
                             "A": 0.0, "B": 10.0, "C": 30.0, "X": 20.0}])
        self.assertEqual(hot_kind(row, CFG).iloc[0], "")
        row.loc[0, "ctx_C"] = 80.0
        self.assertEqual(hot_kind(row, CFG).iloc[0], "F")
        row.loc[0, "chg_24h"] = 45.0           # already ran → skipped
        self.assertEqual(hot_kind(row, CFG).iloc[0], "")

    def test_next_run_after_15m_close(self):
        from altscan.run import next_run
        t = pd.Timestamp("2026-12-06 09:44:59", tz="UTC").timestamp()
        self.assertEqual(pd.Timestamp(next_run(t), unit="s", tz="UTC"), pd.Timestamp("2026-12-06 09:45:10", tz="UTC"))
        t = pd.Timestamp("2026-12-06 09:45:30", tz="UTC").timestamp()
        self.assertEqual(pd.Timestamp(next_run(t), unit="s", tz="UTC"), pd.Timestamp("2026-12-06 10:00:10", tz="UTC"))


class ShadowModeTests(unittest.TestCase):
    def test_shadow_signals_do_not_block_or_count(self):
        from altscan.run import _real
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "s.db")
            now = pd.Timestamp("2026-12-06 10:00", tz="UTC")
            base = dict(a=1, b=1, c=1, x=1, price=1.0, stop=0.9, chg_24h=1, vol_x=1, oi_chg_4h=1,
                        oi_chg_24h=1, funding=0.0, tags="shadow", sectors="", sent=0)
            st.add_signal(ts=now, symbol="AUSDT", kind="F", **base)
            self.assertIsNone(st.last_alert("AUSDT", exclude=("F",)))        # real alerts not blocked
            self.assertEqual(st.last_alert("AUSDT", kinds=("F",)), now)     # F cooldown still works
            st.add_signal(ts=now, symbol="BUSDT", kind="X", **base)
            df = st.signals_df()
            self.assertEqual(list(_real(df, ("F",))["kind"]), ["X"])
            msg = format_daily(df, CFG, since=now - pd.Timedelta(hours=24), shadow_kinds=("F",))[0]
            assert_html(msg)
            self.assertIn("shadow", msg)
            self.assertIn("Tín hiệu 24h qua: 1", msg)
            st.close()


class TierTests(unittest.TestCase):
    def test_small_tier_uses_own_thresholds(self):
        from dataclasses import replace
        row = dict(A=0.0, B=96.0, C=50.0, X=72.0, chg_24h=5.0, F=0.0)
        df = pd.DataFrame([{**row, "tier": "main"}, {**row, "tier": "small"}], index=["M", "S"])
        k = hot_kind(df, CFG)                      # small thresholds None → digest only
        self.assertEqual((k["M"], k["S"]), ("B", ""))
        k2 = hot_kind(df, replace(CFG, small_hot_breakout=95.0))
        self.assertEqual(k2["S"], "B")

    def test_small_coins_do_not_shift_main_rs(self):
        rows = pd.DataFrame({"rs_24h": [5, 1, -3, 50], "rs_72h": [10, 0, -5, 60], "rs_168h": [20, 2, -1, 70]},
                            index=["A", "B", "C", "S"])
        main = pd.Series([True, True, True, False], index=rows.index)
        with_small = snapshot_rs_rank(rows, main=main)
        alone = snapshot_rs_rank(rows.loc[["A", "B", "C"]])
        for s in "ABC":
            self.assertAlmostEqual(with_small[s], alone[s])
        self.assertAlmostEqual(with_small["S"], 1.0)

    def test_digest_has_small_section(self):
        t, btc = MessageAndStoreTests()._table()
        t["tier"] = ["main", "main", "small"]
        t["qv24"] = [5e6, 4e6, 3e5]
        blocks = format_digest(t, btc, CFG)
        for b in blocks:
            assert_html(b)
        self.assertTrue(any("Coin nhỏ" in b for b in blocks))
        self.assertIn("🧊", format_hot("CUSDT", t.loc["CUSDT"], "X"))


class BacktestTests(unittest.TestCase):
    def _bars(self, rows):
        t = pd.date_range(T0, periods=len(rows), freq="h")
        return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=t)

    def test_stop_checked_before_target_in_same_bar(self):
        from altscan.backtest import Costs, ExitRule, simulate_trade
        bars = self._bars([(100, 125, 85, 100)])
        r = simulate_trade(100.0, 0, bars, None, ExitRule("x", sl_pct=10, tp_pct=20, max_hold_h=1),
                           Costs(fee=0, slip_main=0, slip_small=0, funding=False), 0.0)
        self.assertEqual(r["reason"], "stop")
        self.assertAlmostEqual(r["net"], -0.10)

    def test_gap_fills_at_open_and_costs(self):
        from altscan.backtest import Costs, ExitRule, simulate_trade
        bars = self._bars([(101, 102, 99, 101), (80, 82, 78, 81)])        # gap far below the stop
        r = simulate_trade(100.0, 0, bars, None, ExitRule("x", sl_pct=10, tp_pct=20, max_hold_h=5),
                           Costs(fee=0.0005, slip_main=0, slip_small=0, funding=False), 0.0)
        self.assertEqual((r["reason"], r["hold_h"]), ("stop", 2))
        self.assertAlmostEqual(r["net"], 80 / 100 - 1 - 0.001)

    def test_trailing_and_funding(self):
        from altscan.backtest import Costs, ExitRule, simulate_trade
        bars = self._bars([(100, 112, 99, 111), (111, 113, 104, 105), (105, 106, 100, 101)])
        fund = pd.DataFrame({"ts": [T0 + pd.Timedelta(hours=1)], "funding": [-0.002]})
        rule = ExitRule("t", sl_pct=8, trail_act=10, trail_pct=5, max_hold_h=3)
        r = simulate_trade(100.0, 0, bars, fund, rule, Costs(fee=0, slip_main=0, slip_small=0), 0.0)
        self.assertEqual(r["reason"], "trail")                          # peak 112 → stop 106.4 hit in bar 2
        self.assertAlmostEqual(r["exit_px"], 112 * 0.95)
        self.assertAlmostEqual(r["net"], 112 * 0.95 / 100 - 1 + 0.002)   # negative funding is received

    def test_time_exit_at_last_close(self):
        from altscan.backtest import Costs, ExitRule, simulate_trade
        bars = self._bars([(100, 101, 99, 100), (100, 103, 99, 102)])
        r = simulate_trade(100.0, 0, bars, None, ExitRule("x", sl_pct=15, max_hold_h=2),
                           Costs(fee=0, slip_main=0, slip_small=0, funding=False), 0.0)
        self.assertEqual((r["reason"], r["exit_px"]), ("time", 102))

    def test_short_mirrors_long(self):
        from altscan.backtest import Costs, ExitRule, simulate_trade
        nocost = Costs(fee=0, slip_main=0, slip_small=0)
        bars = self._bars([(100, 103, 95, 96), (96, 97, 79, 80)])
        fund = pd.DataFrame({"ts": [T0 + pd.Timedelta(hours=1)], "funding": [0.001]})
        r = simulate_trade(100.0, 0, bars, fund, ExitRule("s", sl_pct=10, tp_pct=20, max_hold_h=5), nocost, 0.0, side=-1)
        self.assertEqual(r["reason"], "target")
        self.assertAlmostEqual(r["net"], 0.20 + 0.001)                 # short receives positive funding
        up = self._bars([(100, 111, 99, 110)])
        r2 = simulate_trade(100.0, 0, up, None, ExitRule("s", sl_pct=10, tp_pct=20, max_hold_h=5),
                            Costs(fee=0, slip_main=0, slip_small=0, funding=False), 0.0, side=-1)
        self.assertEqual(r2["reason"], "stop")
        self.assertAlmostEqual(r2["net"], -0.10)

    def test_portfolio_sizing_and_limits(self):
        from altscan.backtest import PortfolioCfg, run_portfolio
        t0 = pd.Timestamp("2026-11-10 01:00", tz="UTC")
        rows = []
        for i in range(4):
            rows.append({"symbol": f"C{i}", "entry_time": t0 + pd.Timedelta(minutes=i), "entry_px": 100.0,
                         "exit_time": t0 + pd.Timedelta(hours=5), "hold_h": 5, "net": 0.2, "sl_dist": 0.1,
                         "path": np.array([101, 102, 103, 104, 120.0])})
        pr = run_portfolio(pd.DataFrame(rows), PortfolioCfg(risk=0.01, max_pos=3))
        self.assertEqual(pr["trades"], 3)                          # 4th skipped: max 3 positions
        self.assertEqual(pr["skipped"]["full"], 1)
        self.assertAlmostEqual(pr["final"], 1 + 3 * 0.1 * 0.2)     # notional = 1% / 10% = 0.1 × equity
        self.assertAlmostEqual(pr["equity"].iloc[-1], pr["final"])


class FadeTests(unittest.TestCase):
    def test_short_tracker_win_and_loss(self):
        from dataclasses import replace
        from altscan.tracker import evaluate, kind_params
        side, win, loss, horizon = kind_params("R", replace(CFG, fade_tp_pct=10.0, fade_sl_pct=5.0, fade_hold_h=24))
        self.assertEqual((side, win, loss, horizon), (-1, 10.0, 5.0, 24))
        t = pd.date_range(T0, periods=3, freq="h")
        down = pd.DataFrame({"high": [101.0, 100.0, 95.0], "low": [99.0, 92.0, 89.0], "close": [100.0, 93.0, 90.0]}, index=t)
        self.assertEqual(evaluate(100.0, down, horizon, win, loss, side=side)["outcome"], "win")   # −11% low
        up = pd.DataFrame({"high": [103.0, 106.0, 107.0], "low": [99.0, 101.0, 104.0], "close": [102.0, 105.0, 106.0]}, index=t)
        r = evaluate(100.0, up, horizon, win, loss, side=side)
        self.assertEqual(r["outcome"], "loss")                                                # +6% high
        self.assertLess(r["max_dn"], 0)
        self.assertEqual(kind_params("B", CFG), (1, CFG.win_pct, CFG.loss_pct, CFG.horizon_h))

    def test_market_regime_and_digest_line(self):
        from altscan.alerts import market_regime
        t, btc = MessageAndStoreTests()._table()
        t["tier"] = "main"
        t["chg_168h"] = [-5.0, -2.0, 4.0]
        t["ema50_4h"] = t["close"] * np.array([0.9, 1.1, 1.1])
        reg = market_regime(t)
        self.assertAlmostEqual(reg["alt7d"], -2.0)
        self.assertAlmostEqual(reg["breadth"], 1 / 3)
        blocks = format_digest(t, btc, CFG)
        self.assertIn("Thị trường alt", blocks[0])
        self.assertIn("yếu", blocks[0])
        for b in blocks:
            assert_html(b)


class ScreenerTests(unittest.TestCase):
    def _t(self):
        return pd.DataFrame({
            "close": [1.0, 2.0, 3.0, 4.0], "atr_4h": [0.05, np.nan, 0.1, 0.1],
            "oi_mcap": [0.25, 0.05, np.nan, 0.1], "top_acc": [1.4, 0.9, np.nan, 1.2],
            "ls_acc": [2.5, 1.2, 3.0, 2.1], "oi_usd": [5e6, 5e6, 1e6, 3e6],
        }, index=["AUSDT", "BUSDT", "CUSDT", "DUSDT"])

    def test_long_gate_is_or_and_nan_fails(self):
        from dataclasses import replace
        from altscan.screener import long_gate
        t = self._t()
        self.assertEqual(long_gate(t, replace(CFG, long_gate=True)).tolist(), [True, True, False, False])
        self.assertTrue(long_gate(t, replace(CFG, long_gate=False)).all())

    def test_fade_needs_weak_market_crowd_long_and_oi(self):
        from altscan.screener import fade_mask
        t = self._t()
        hot = pd.Series(True, index=t.index)
        self.assertEqual(fade_mask(t, hot, -3.0, CFG).tolist(), [True, False, False, True])
        self.assertFalse(fade_mask(t, hot, 1.0, CFG).any())                      # alt market not weak
        self.assertFalse(fade_mask(t, pd.Series(False, index=t.index), -3.0, CFG).any())

    def test_levels_long_short_and_fallback(self):
        from altscan.screener import levels
        t = self._t()
        lv = levels(t.loc["AUSDT"], "B", CFG)
        self.assertEqual((lv.side, lv.hold_h), (1, CFG.horizon_h))
        self.assertAlmostEqual(lv.tp, 1.2)
        self.assertAlmostEqual(lv.sl, 0.9)
        from dataclasses import replace
        atr_cfg = replace(CFG, fade_sl_atr=2.0, fade_tp_atr=4.0)
        s = levels(t.loc["AUSDT"], "R", atr_cfg)                               # ATR 0.05 → SL +0.10, TP −0.20
        self.assertEqual(s.side, -1)
        self.assertAlmostEqual(s.sl, 1.0 + 2.0 * 0.05)
        self.assertAlmostEqual(s.tp, 1.0 - 4.0 * 0.05)
        self.assertAlmostEqual(s.rr, 2.0)
        p = levels(t.loc["AUSDT"], "R", CFG)                                    # default: fixed % (TP −18 / SL +10)
        self.assertAlmostEqual(p.sl, 1.0 * (1 + CFG.fade_sl_pct / 100))
        self.assertAlmostEqual(p.tp, 1.0 * (1 - CFG.fade_tp_pct / 100))
        self.assertEqual((p.hold_h, CFG.fade_tp_pct, CFG.fade_sl_pct), (72, 18.0, 10.0))
        f = levels(t.loc["BUSDT"], "R", CFG)                                    # no ATR → % levels
        self.assertAlmostEqual(f.sl, 2.0 * (1 + CFG.fade_sl_pct / 100))
        self.assertAlmostEqual(f.tp, 2.0 * (1 - CFG.fade_tp_pct / 100))

    def test_alert_blocks_are_valid_html_with_levels(self):
        from altscan.alerts import format_fade
        from altscan.screener import levels
        t, _ = MessageAndStoreTests()._table()
        r = t.loc["B<&>USDT"].copy()
        r["oi_usd"], r["oi_mcap"], r["ls_acc"], r["top_acc"], r["qv24"] = 3e6, 0.31, 2.4, 1.7, 2e7
        lv = levels(r, "R", CFG)
        msg = format_fade("B<&>USDT", r, lv, -4.0, "BTC <dump>")
        assert_html(msg)
        self.assertIn("SHORT", msg)
        self.assertIn("TP", msg)
        msg = format_hot("B<&>USDT", r, "B", None, lv=levels(r, "B", CFG))
        assert_html(msg)
        self.assertIn("LONG", msg)
        self.assertIn("OI/vốn hoá 0.31", msg)

    def test_store_migrates_old_db_and_tracker_uses_stored_levels(self):
        import sqlite3
        from altscan.store import SCHEMA
        from altscan.tracker import update_all
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            db = sqlite3.connect(path)
            db.executescript(SCHEMA)                                             # pre-migration schema
            db.close()
            st = Store(path)
            now = T0 + pd.Timedelta(minutes=10)
            st.add_signal(ts=now, symbol="AUSDT", kind="R", a=0, b=90, c=0, x=70, price=100.0, stop=104.0,
                          target=92.0, hold_h=48, tags="", sectors="", sent=0)
            close = np.r_[100.0, 99.0, 96.0, 93.0, 91.0, np.full(60, 91.0)]
            kl = klines(close, spread=0.001)
            n = update_all(st, {"AUSDT": kl}, CFG, now=end_of(kl))
            self.assertEqual(n, 1)
            r = st.signals_df().iloc[0]
            self.assertEqual(r["outcome"], "win")                                # −8% target before +4% stop
            self.assertEqual(int(r["done"]), 1)                                  # 48h horizon from the row
            st.close()

    def test_coingecko_matching(self):
        from data_loaders.coingecko import match_binance, split_base
        self.assertEqual(split_base("1000PEPEUSDT"), ("pepe", 1000.0))
        self.assertEqual(split_base("1INCHUSDT"), ("1inch", 1.0))
        self.assertEqual(split_base("1MBABYDOGEUSDT"), ("babydoge", 1e6))
        mk = [{"id": "pepe", "symbol": "pepe", "current_price": 1e-5, "market_cap": 4e9, "circulating_supply": 4e14},
              {"id": "fake-pepe", "symbol": "pepe", "current_price": 2.0, "market_cap": 1e6, "circulating_supply": 5e5}]
        m = match_binance(mk, {"1000PEPEUSDT": 0.0101, "NOPEUSDT": 1.0})
        self.assertEqual(list(m), ["1000PEPEUSDT"])
        self.assertEqual(m["1000PEPEUSDT"].cg_id, "pepe")


def hourly_end(kl):
    return kl["close_time"].iloc[-1]


if __name__ == "__main__":
    unittest.main()
