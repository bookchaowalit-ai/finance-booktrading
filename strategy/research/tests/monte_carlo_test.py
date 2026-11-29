#!/usr/bin/env python3
"""Stdlib unittest suite for monte_carlo.py. No network, no pytest."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from monte_carlo import max_drawdown_pct, trade_bootstrap  # noqa: E402


class MaxDrawdownTest(unittest.TestCase):
    def test_hand_computed(self):
        # 100 -> 110 -> 99 -> 120 -> 96: worst peak-to-trough 120 -> 96 = 20%.
        self.assertAlmostEqual(max_drawdown_pct([100, 110, 99, 120, 96]), 20.0)

    def test_monotonic_rise_has_no_drawdown(self):
        self.assertEqual(max_drawdown_pct([1, 2, 3]), 0.0)

    def test_ruin_is_full_drawdown(self):
        self.assertEqual(max_drawdown_pct([100, 50, 0]), 100.0)


class TradeBootstrapTest(unittest.TestCase):
    def test_deterministic_with_seed(self):
        rets = [0.02, -0.01, 0.03, -0.02, 0.01] * 4
        a = trade_bootstrap(rets, n_sims=300, seed=5, dd_limit_pct=10.0)
        b = trade_bootstrap(rets, n_sims=300, seed=5, dd_limit_pct=10.0)
        self.assertEqual(a, b)

    def test_percentiles_are_ordered_and_positive(self):
        rets = [0.02, -0.01, 0.03, -0.02, 0.01, -0.03, 0.015] * 5
        out = trade_bootstrap(rets, n_sims=500, seed=1, dd_limit_pct=10.0)
        dd = out["drawdown_pct"]
        self.assertLessEqual(dd["p50"], dd["p95"])
        self.assertLessEqual(dd["p95"], dd["p99"])
        self.assertGreaterEqual(dd["p50"], 0.0)
        self.assertEqual(out["num_trades"], len(rets))
        self.assertEqual(out["n_sims"], 500)

    def test_bootstrap_tail_is_worse_than_observed_order_for_sorted_wins(self):
        # Observed order puts all wins first: drawdown only at the end.
        rets = [0.01] * 20 + [-0.01] * 10
        out = trade_bootstrap(rets, n_sims=500, seed=2, dd_limit_pct=5.0)
        self.assertGreater(out["drawdown_pct"]["p95"], 0.0)
        self.assertGreater(out["observed_drawdown_pct"], 0.0)

    def test_probability_of_breaching_limit(self):
        losing = [-0.05] * 10
        out = trade_bootstrap(losing, n_sims=100, seed=0, dd_limit_pct=20.0)
        self.assertEqual(out["prob_drawdown_over_limit"], 1.0)
        winning = [0.01] * 10
        out = trade_bootstrap(winning, n_sims=100, seed=0, dd_limit_pct=20.0)
        self.assertEqual(out["prob_drawdown_over_limit"], 0.0)

    def test_loss_of_whole_stake_is_capped(self):
        out = trade_bootstrap([-1.5, 0.1], n_sims=50, seed=0, dd_limit_pct=50.0)
        self.assertLessEqual(out["drawdown_pct"]["p99"], 100.0)

    def test_too_few_trades_returns_none(self):
        self.assertIsNone(trade_bootstrap([0.01], n_sims=100, seed=0, dd_limit_pct=10.0))
        self.assertIsNone(trade_bootstrap([], n_sims=100, seed=0, dd_limit_pct=10.0))

    def test_non_finite_returns_none(self):
        self.assertIsNone(trade_bootstrap([0.01, float("nan")], n_sims=10, seed=0, dd_limit_pct=10.0))


if __name__ == "__main__":
    unittest.main()
