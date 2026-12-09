"""Offline tests for altscan.fund_b (synthetic prices, fake OKX client, no network)."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from altscan import fund_b as fb


def _market(n_days=260, n_coins=50, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n_days, freq="D", tz="UTC")
    cols = ["BTCUSDT", "ETHUSDT"] + [f"C{i}USDT" for i in range(n_coins)]
    drift = np.r_[0.002, 0.001, np.linspace(-0.004, 0.004, n_coins)]
    lr = rng.normal(drift, 0.03, size=(n_days, len(cols)))
    close = pd.DataFrame(100 * np.exp(np.cumsum(lr, 0)), index=idx, columns=cols)
    adv = pd.DataFrame(1e8, index=idx, columns=cols)
    since = {fb.okx_base(c): pd.Timestamp("2020-01-01", tz="UTC") for c in cols}
    return close, adv, since


class Signals(unittest.TestCase):
    def test_trend_sign(self):
        up = pd.Series(np.linspace(100, 200, 300), index=pd.date_range("2025-01-01", periods=300, tz="UTC"))
        self.assertGreater(fb.trend_weight(up).iloc[-1], 0)
        self.assertLess(fb.trend_weight(up[::-1].set_axis(up.index)).iloc[-1], 0)
        self.assertLessEqual(fb.trend_weight(up).abs().max(), 1.5)

    def test_momentum_only_changes_on_rebalance_days(self):
        close, adv, since = _market()
        W = fb.mom_weight(close, fb.mom_universe(close, adv, since))
        changed = W.diff().abs().sum(1) > 1e-12
        reb = ((close.index - fb.EPOCH).days % 7) == 0
        self.assertFalse((changed & ~reb).iloc[1:].any())
        live = W[W.abs().sum(1) > 0]
        self.assertTrue(len(live))
        self.assertAlmostEqual(float(live.iloc[-1].sum()), 0.0, places=9)     # dollar neutral
        # 52 coins: only the k=10 variants have ≥ 4k names (k=20 needs 80) → gross ≤ 0.5, a bit less after netting
        self.assertGreater(float(live.iloc[-1].abs().sum()), 0.3)
        self.assertLessEqual(float(live.iloc[-1].abs().sum()), 0.5 + 1e-9)

    def test_okx_filter(self):
        close, adv, since = _market()
        since["C0"] = pd.Timestamp("2100-01-01", tz="UTC")
        U = fb.mom_universe(close, adv, since)
        self.assertFalse(U["C0USDT"].any())

    def test_targets(self):
        close, adv, since = _market()
        tg = fb.targets(close, adv, since)
        self.assertEqual(tg.day, close.index[-1])
        self.assertEqual(set(tg.scale), {"Trend BTC", "Trend ETH", "Momentum"})
        self.assertTrue(all(0 <= k <= fb.VT_CAP for k in tg.scale.values()))
        exp = sum(tg.sleeves[n].reindex(tg.weights.index).fillna(0) * tg.scale[n] / 3 for n in tg.sleeves)
        np.testing.assert_allclose(exp.to_numpy(), tg.weights.to_numpy(), atol=1e-12)


class PaperBook(unittest.TestCase):
    def test_mark_rebalance_and_cost(self):
        close, adv, since = _market()
        with tempfile.TemporaryDirectory() as d:
            book = fb.Book(Path(d) / "f.db")
            d1 = close.index[-2]
            tg1 = fb.Targets(d1, pd.Series({"BTCUSDT": 0.5, "C1USDT": -0.25}), {}, {}, {})
            r1, pos1 = fb.paper_step(book, tg1, close, adv, 10_000, 1.0, 0.1)
            self.assertAlmostEqual(r1.cost, 7500 * fb.cost_side(1e8))
            book.save("paper", f"{d1:%Y-%m-%d}", r1.__dict__, pos1)
            d2 = close.index[-1]
            tg2 = fb.Targets(d2, pd.Series({"BTCUSDT": 0.5}), {}, {}, {})
            r2, pos2 = fb.paper_step(book, tg2, close, adv, 10_000, 1.0, 0.1,
                                     fund_fn=lambda usd, s, e: 0.001 * sum(usd.values()))
            q_btc, q_c1 = pos1["BTCUSDT"][0], pos1["C1USDT"][0]
            price = q_btc * (close.at[d2, "BTCUSDT"] - close.at[d1, "BTCUSDT"]) + q_c1 * (close.at[d2, "C1USDT"] - close.at[d1, "C1USDT"])
            self.assertAlmostEqual(r2.price, price, places=6)
            self.assertNotIn("C1USDT", pos2)                     # closed (target 0)
            self.assertIn("BÁN C1" if q_c1 > 0 else "MUA C1", " ".join(r2.trades))
            self.assertAlmostEqual(r2.equity, r1.equity + price - r2.fund - r2.cost, places=6)

    def test_band_skips_small_change(self):
        close, adv, since = _market()
        with tempfile.TemporaryDirectory() as d:
            book = fb.Book(Path(d) / "f.db")
            d1, d2 = close.index[-2], close.index[-1]
            r1, pos1 = fb.paper_step(book, fb.Targets(d1, pd.Series({"BTCUSDT": 0.5}), {}, {}, {}), close, adv, 1e4, 1.0, 0.1)
            book.save("paper", f"{d1:%Y-%m-%d}", r1.__dict__, pos1)
            r2, _ = fb.paper_step(book, fb.Targets(d2, pd.Series({"BTCUSDT": 0.51}), {}, {}, {}), close, adv, 1e4, 1.0, 0.1)
            self.assertEqual(r2.trades, [])


class FakeOKX:
    def __init__(self, hedge=False):
        self.orders, self.hedge = [], hedge
        self.pos = {"BTCUSDT": {"amt": 0.1, "mark": 50_000.0}, "OLDUSDT": {"amt": -10.0, "mark": 2.0}}

    def hedge_mode(self): return self.hedge
    def equity_usdt(self): return 10_000.0
    def positions(self): return self.pos
    def supports(self, s): return s != "NOPEUSDT"
    def filters(self, s): return {"min_qty": 0.0}
    def set_leverage(self, s, lev, mgn_mode="isolated"): pass

    def market(self, s, side, qty, reduce_only=False, td_mode="isolated", client_id=None):
        self.orders.append((s, side, round(qty, 6), reduce_only, td_mode))
        return {"avgPrice": "1", "executedQty": str(qty)}


class OKXRebalance(unittest.TestCase):
    def _tg(self, close):
        return fb.Targets(close.index[-1], pd.Series({"BTCUSDT": 0.25, "NOPEUSDT": 0.1}), {}, {}, {})

    def test_orders(self):
        close, adv, since = _market()
        c = FakeOKX()
        r = fb.okx_rebalance(c, self._tg(close), close, 1.0, 0.1, 10.0, 3, commit=True)
        sides = {o[0]: o for o in c.orders}
        self.assertEqual(sides["BTCUSDT"][1], "sell")             # 5000 → 2500 USD
        self.assertTrue(sides["BTCUSDT"][3])                       # reduce only
        self.assertEqual(sides["OLDUSDT"][1], "buy")              # close the short
        self.assertTrue(all(o[4] == "cross" for o in c.orders))
        self.assertTrue(any("NOPE" in e for e in r.errors))

    def test_dry_and_hedge(self):
        close, adv, since = _market()
        c = FakeOKX()
        r = fb.okx_rebalance(c, self._tg(close), close, 1.0, 0.1, 10.0, 3, commit=False)
        self.assertEqual(c.orders, [])
        self.assertTrue(all("chưa gửi" in t for t in r.trades))
        r = fb.okx_rebalance(FakeOKX(hedge=True), self._tg(close), close, 1.0, 0.1, 10.0, 3, commit=True)
        self.assertTrue(r.errors and not np.isfinite(r.equity))


class Report(unittest.TestCase):
    def test_format(self):
        close, adv, since = _market()
        tg = fb.targets(close, adv, since)
        with tempfile.TemporaryDirectory() as d:
            book = fb.Book(Path(d) / "f.db")
            r = fb.DayResult("paper", "2025-09-01", 10_000.0, errors=["a <b> & c"])
            m = fb.format_report(tg, [r], book, season="Đông")
        self.assertIn("Quỹ B", m)
        self.assertIn("a &lt;b&gt; &amp; c", m)
        self.assertIn("Trend BTC", m)


if __name__ == "__main__":
    unittest.main()
