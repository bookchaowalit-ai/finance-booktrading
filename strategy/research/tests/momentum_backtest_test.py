"""Tests for momentum_backtest.py (stdlib unittest, no network)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import momentum_backtest as m


def days(n, start=17_000):
    import datetime as dt

    base = dt.date(2016, 7, 18) + dt.timedelta(days=start - 17_000)
    return [(base + dt.timedelta(days=i)).isoformat() for i in range(n)]


def series(prices):
    return dict(zip(days(len(prices)), prices, strict=True))


class MomentumBacktestTest(unittest.TestCase):
    def test_signal_rules(self):
        closes = [100.0] * 60 + [110.0]
        self.assertTrue(m.signal(closes, 60, "sma50"))
        self.assertFalse(m.signal([100.0] * 60 + [90.0], 60, "sma50"))
        self.assertIsNone(m.signal(closes, 10, "sma50"))
        self.assertTrue(m.signal(closes, 60, "tsmom90") is None)
        self.assertTrue(m.signal([1.0] * 91 + [2.0], 91, "tsmom90"))

    def test_hold_of_one_coin_matches_its_price_change(self):
        prices = [100.0 * (1.001**i) for i in range(400)]
        res = m.run({"A": series(prices)}, "hold", 0.0)
        total = m.equity(res["returns"])[-1]
        # Earns from the close after the warm-up to the last close.
        self.assertAlmostEqual(total, prices[-1] / prices[m.WARMUP], places=9)

    def test_no_look_ahead(self):
        base = [100.0 + (i % 17) for i in range(500)]
        changed = base[:300] + [p * 3 for p in base[300:]]
        a = m.run({"A": series(base)}, "sma50", 0.0)
        b = m.run({"A": series(changed)}, "sma50", 0.0)
        # Returns up to the day before the change are identical.
        n = 300 - (m.WARMUP + 1)
        self.assertEqual(a["returns"][: n - 1], b["returns"][: n - 1])

    def test_out_of_market_in_a_downtrend(self):
        prices = [100.0] * 250 + [100.0 * (0.99**i) for i in range(1, 200)]
        res = m.run({"A": series(prices)}, "sma50", 0.0)
        self.assertEqual(res["exposure"][-1], 0.0)
        self.assertAlmostEqual(res["returns"][-1], 0.0)

    def test_costs_reduce_returns(self):
        prices = [100.0 + 10 * ((i // 20) % 2) for i in range(600)]
        free = m.stats(m.run({"A": series(prices)}, "sma50", 0.0)["returns"])["total_return"]
        paid = m.stats(m.run({"A": series(prices)}, "sma50", 0.01)["returns"])["total_return"]
        self.assertLess(paid, free)

    def test_late_coin_joins_the_basket(self):
        a = series([100.0 * (1.001**i) for i in range(500)])
        b_prices = [50.0] * 300
        b = dict(zip(days(300, start=17_200), b_prices, strict=True))
        res = m.run({"A": a, "B": b}, "hold", 0.0)
        self.assertEqual(len(res["returns"]), 500 - m.WARMUP - 1)

    def test_drawdown(self):
        self.assertAlmostEqual(m.max_drawdown([0.5, -0.5]), 0.5)


if __name__ == "__main__":
    unittest.main()
