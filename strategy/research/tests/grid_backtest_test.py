"""Tests for grid_backtest.py (stdlib unittest, no network)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from futures_backtest import Bar
from grid_backtest import (
    PRESETS,
    GridConfig,
    Order,
    SimState,
    classify,
    fill_sell,
    max_drawdown,
    run,
    trend_of,
    window_pnl,
)


def wave(n, amplitude=0.04, period=12, base=1000.0, wick=0.002):
    bars = []
    prev = base
    for i in range(n):
        close = base * (1 + amplitude * math.sin(2 * math.pi * i / period))
        hi = max(prev, close) * (1 + wick)
        lo = min(prev, close) * (1 - wick)
        bars.append(Bar(i * 3_600_000, prev, hi, lo, close, 1.0))
        prev = close
    return bars


def cfg_for(preset):
    return GridConfig(symbol="TEST", **preset)


class GridBacktestTest(unittest.TestCase):
    def test_sell_above_lot_books_profit_after_both_fees(self):
        st = SimState(lots={100.0: [1.0, 0]})
        journal = []
        fill_sell(st, Order("SELL", 102.0, 1.0, 0, 2.0), journal, 1)
        expected = 2.0 - (100.0 + 102.0) * 0.001
        self.assertAlmostEqual(st.cumulative_pnl, expected)
        self.assertEqual(st.lots, {})
        self.assertEqual(st.trades, 1)

    def test_sell_takes_highest_lot_below_its_price_first(self):
        st = SimState(lots={90.0: [1.0, 0], 99.0: [1.0, 1], 120.0: [1.0, 2]})
        fill_sell(st, Order("SELL", 100.0, 1.0, 3, 1.0), [], 3)
        self.assertEqual(sorted(st.lots), [90.0, 120.0])

    def test_sell_with_no_lot_below_takes_oldest_at_a_loss(self):
        st = SimState(lots={120.0: [1.0, 5], 110.0: [1.0, 2]})
        fill_sell(st, Order("SELL", 100.0, 1.0, 6, 1.0), [], 6)
        self.assertEqual(list(st.lots), [120.0])
        self.assertLess(st.cumulative_pnl, 0)

    def test_regime_and_trend_thresholds(self):
        self.assertEqual(classify(95), "extreme")
        self.assertEqual(classify(80), "high_vol")
        self.assertEqual(classify(50), "normal")
        self.assertEqual(classify(10), "low_vol")
        self.assertEqual(trend_of([100.0] * 20 + [90.0] * 10), "bearish")
        self.assertEqual(trend_of([100.0] * 30), "neutral")

    def test_oscillating_market_produces_round_trips(self):
        preset = dict(PRESETS["XRP"], order_size=1.0, stop_loss_pct=1000)
        res = run(wave(2000), cfg_for(preset), preset, 1.0, "resume")
        self.assertGreater(res["round_trips"], 10)
        self.assertEqual(len(res["_equity"]), 2000 - 100)

    def test_volatility_spike_halts_for_good_as_live(self):
        bars = wave(400, amplitude=0.005)
        last = bars[-1].close
        for k in range(50):
            t = (400 + k) * 3_600_000
            bars.append(Bar(t, last, last * 1.06, last * 0.94, last, 1.0))
        bars += [
            Bar((450 + k) * 3_600_000, b.open, b.high, b.low, b.close, 1.0)
            for k, b in enumerate(wave(300, amplitude=0.005))
        ]
        preset = dict(PRESETS["XRP"], order_size=1.0)
        live = run(bars, cfg_for(dict(preset)), preset, 1.0, "as_live")
        self.assertTrue(live["halts"])
        first_halt = live["halts"][0]["reason"]
        self.assertIn(first_halt, ("extreme", "flash_crash"))
        resumed = run(bars, cfg_for(dict(preset)), preset, 1.0, "resume")
        self.assertLess(resumed["share_halted"], live["share_halted"])

    def test_drawdown_and_windows(self):
        self.assertEqual(max_drawdown([0, 5, 2, 7, 1]), 6)
        eq = [float(i) for i in range(30 * 24 * 2)]
        self.assertEqual(window_pnl(eq), [719.0, 720.0])


if __name__ == "__main__":
    unittest.main()
