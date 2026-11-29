#!/usr/bin/env python3
"""Stdlib unittest suite for attribution.py. No network, no pytest."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from attribution import attribute, expectancy, trade_costs  # noqa: E402
from futures_backtest import Trade  # noqa: E402


def trade(side="long", entry=100.02, exit_=109.978, qty=1.0, pnl=None, fees=0.5, funding=0.1, reason="signal_exit"):
    if pnl is None:
        pnl = qty * ((exit_ - entry) if side == "long" else (entry - exit_))
    return Trade(0, 1, side, entry, exit_, qty, pnl, fees, funding, reason)


class TradeCostsTest(unittest.TestCase):
    def test_long_trade_components_add_up(self):
        c = trade_costs(trade(), slippage_bps=2.0)
        self.assertAlmostEqual(c["slippage"], 0.02 + 0.022, places=9)
        self.assertAlmostEqual(c["gross"], 10.0, places=9)
        self.assertAlmostEqual(c["fees"], 0.5)
        self.assertAlmostEqual(c["funding"], 0.1)
        self.assertAlmostEqual(c["net"], 10.0 - 0.042 - 0.5 - 0.1, places=9)

    def test_short_trade_slippage(self):
        # Short: sell at 99.98 (raw 100), buy back at 90.018 (raw 90).
        t = trade(side="short", entry=99.98, exit_=90.018)
        c = trade_costs(t, slippage_bps=2.0)
        self.assertAlmostEqual(c["slippage"], 0.02 + 0.018, places=9)
        self.assertAlmostEqual(c["gross"], 10.0, places=9)

    def test_received_funding_is_a_gain(self):
        c = trade_costs(trade(funding=-0.3), slippage_bps=0.0)
        self.assertAlmostEqual(c["net"], c["gross"] - 0.5 + 0.3, places=9)


class LiquidationCapTest(unittest.TestCase):
    def test_capped_loss_is_its_own_component(self):
        # Uncapped loss at the fills is -30.04; the margin cap holds it at -20.
        t = trade(side="long", entry=100.02, exit_=69.98, pnl=-20.0, reason="liquidated")
        c = trade_costs(t, slippage_bps=2.0)
        self.assertAlmostEqual(c["liquidation_cap"], 30.04 - 20.0, places=9)
        self.assertAlmostEqual(c["gross"], (69.98 - 100.02) + c["slippage"], places=9)
        self.assertAlmostEqual(
            c["net"], c["gross"] - c["slippage"] - c["fees"] - c["funding"] + c["liquidation_cap"], places=9
        )

    def test_uncapped_trade_has_no_cap(self):
        self.assertEqual(trade_costs(trade(), slippage_bps=2.0)["liquidation_cap"], 0.0)


class SignedSlippageTest(unittest.TestCase):
    def test_negative_slippage_is_a_gain_not_a_cost(self):
        # -2 bps: the long buys at 99.98 (raw 100) and sells at 110.022 (raw 110).
        t = trade(side="long", entry=99.98, exit_=110.022)
        c = trade_costs(t, slippage_bps=-2.0)
        self.assertAlmostEqual(c["slippage"], -(0.02 + 0.022), places=9)
        self.assertAlmostEqual(c["gross"], 10.0, places=9)


class ExpectancyTest(unittest.TestCase):
    def test_hand_computed(self):
        out = expectancy([2.0, -1.0, 3.0, -1.0])
        self.assertAlmostEqual(out["win_rate"], 0.5)
        self.assertAlmostEqual(out["avg_win"], 2.5)
        self.assertAlmostEqual(out["avg_loss"], 1.0)
        self.assertAlmostEqual(out["expectancy"], 0.75)
        self.assertAlmostEqual(out["expectancy_r"], 0.75)  # 1R = average loss

    def test_r_unit_is_the_average_loss(self):
        out = expectancy([4.0, -2.0, -2.0])
        self.assertAlmostEqual(out["r_unit"], 2.0)
        self.assertAlmostEqual(out["expectancy_r"], 0.0)

    def test_no_losses_has_no_r(self):
        out = expectancy([1.0, 2.0])
        self.assertIsNone(out["expectancy_r"])
        self.assertAlmostEqual(out["expectancy"], 1.5)

    def test_empty(self):
        out = expectancy([])
        self.assertEqual(out["trades"], 0)
        self.assertIsNone(out["expectancy"])


class AttributeTest(unittest.TestCase):
    def test_groups_and_totals(self):
        trades = [
            trade(side="long", reason="signal_exit"),
            trade(side="short", entry=99.98, exit_=105.021, reason="signal_flip"),
            trade(side="long", entry=100.02, exit_=79.984, pnl=-20.0, reason="liquidated"),
        ]
        out = attribute(trades, slippage_bps=2.0, initial_equity=1000.0)
        totals = out["totals"]
        self.assertAlmostEqual(
            totals["net"],
            totals["gross"] - totals["slippage"] - totals["fees"] - totals["funding"] + totals["liquidation_cap"],
            places=9,
        )
        self.assertEqual(set(out["by_side"]), {"long", "short"})
        self.assertEqual(out["by_side"]["long"]["trades"], 2)
        self.assertEqual(set(out["by_exit"]), {"signal_exit", "signal_flip", "liquidated"})
        self.assertAlmostEqual(sum(g["net"] for g in out["by_exit"].values()), totals["net"], places=9)
        self.assertAlmostEqual(totals["net_pct_of_equity"], totals["net"] / 1000.0 * 100.0)
        self.assertIn("expectancy_r", out["expectancy"])

    def test_per_trade_slippage_keeps_every_group_consistent(self):
        trades = [trade(side="long"), trade(side="short", entry=99.98, exit_=90.018)]
        out = attribute(trades, slippage_bps=[2.0, 0.0], initial_equity=1000.0)
        self.assertAlmostEqual(sum(g["gross"] for g in out["by_side"].values()), out["totals"]["gross"], places=9)
        self.assertAlmostEqual(out["by_side"]["short"]["slippage"], 0.0)

    def test_no_trades(self):
        out = attribute([], slippage_bps=2.0, initial_equity=1000.0)
        self.assertEqual(out["totals"]["trades"], 0)
        self.assertEqual(out["by_side"], {})


if __name__ == "__main__":
    unittest.main()
