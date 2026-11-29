#!/usr/bin/env python3
"""Stdlib unittest suite for risk_metrics.py. No network, no pytest."""

from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from futures_backtest import Bar, StrategyConfig  # noqa: E402
from monte_carlo import trade_bootstrap  # noqa: E402
from risk_metrics import (  # noqa: E402
    DEFAULT_SCENARIOS,
    Scenario,
    apply_shock,
    daily_returns,
    historical_var,
    stress_test,
    var_cvar,
)

DAY = 86_400_000
HOUR = 3_600_000


def bar(i, price):
    return Bar(i * HOUR, price, price * 1.001, price * 0.999, price, 1.0)


def hourly_curve(equities_by_day, start_day=0, hours=24):
    """Hourly equity points; each day's values ramp to the listed close."""
    out = []
    for k, close in enumerate(equities_by_day):
        d = start_day + k
        for h in range(hours):
            out.append(((d * 24 + h) * HOUR, close))
    return out


class DailyReturnsTest(unittest.TestCase):
    def test_close_to_close_over_full_days(self):
        rets = daily_returns(hourly_curve([100.0, 110.0, 99.0]))
        self.assertEqual(len(rets), 2)
        self.assertAlmostEqual(rets[0], 0.1)
        self.assertAlmostEqual(rets[1], 99.0 / 110.0 - 1.0)

    def test_first_full_day_uses_start_equity(self):
        rets = daily_returns(hourly_curve([95.0, 99.0]), start_equity=100.0)
        self.assertEqual(len(rets), 2)
        self.assertAlmostEqual(rets[0], -0.05)

    def test_partial_days_are_not_daily_samples(self):
        # Window starts at 06:00 and ends at 12:00 the next day: no full day.
        curve = [((6 + h) * HOUR, 100.0 + h) for h in range(30)]
        self.assertEqual(daily_returns(curve, start_equity=100.0, bar_ms=HOUR), [])

    def test_full_day_after_a_partial_first_day_counts(self):
        # Starts 06:00 on day 0; day 1 is complete and day 0 ends at midnight.
        curve = [((6 + h) * HOUR, 100.0) for h in range(18)] + [((24 + h) * HOUR, 110.0) for h in range(24)]
        rets = daily_returns(curve, start_equity=100.0, bar_ms=HOUR)
        self.assertEqual(len(rets), 1)
        self.assertAlmostEqual(rets[0], 0.1)

    def test_day_with_missing_bars_is_not_full(self):
        day0 = hourly_curve([100.0])
        day1 = [(24 * HOUR, 105.0), (25 * HOUR, 106.0), (47 * HOUR, 110.0)]
        self.assertEqual(daily_returns(day0 + day1, bar_ms=HOUR), [])

    def test_bars_longer_than_a_day_are_not_daily(self):
        weekly = [(i * 7 * DAY, 100.0 + i) for i in range(10)]
        self.assertEqual(daily_returns(weekly), [])

    def test_gaps_are_not_counted_as_one_day(self):
        curve = hourly_curve([100.0, 110.0]) + hourly_curve([90.0, 99.0], start_day=3)
        rets = daily_returns(curve)
        self.assertEqual(len(rets), 2)
        self.assertAlmostEqual(rets[0], 0.1)
        self.assertAlmostEqual(rets[1], 0.1)

    def test_short_or_zero_curves(self):
        self.assertEqual(daily_returns([]), [])
        self.assertEqual(daily_returns([(0, 100.0)]), [])
        self.assertEqual(daily_returns(hourly_curve([0.0, 0.0])), [])


class VarTest(unittest.TestCase):
    def test_hand_computed_quantile(self):
        rets = [i / 100.0 for i in range(-10, 90)]  # 100 values, -10%..+89%
        # 5% lower quantile with linear interpolation: index 4.95 -> -5.05%
        self.assertAlmostEqual(historical_var(rets, 0.95), 0.0505, places=9)

    def test_cvar_is_at_least_var(self):
        rng = random.Random(3)
        rets = [rng.gauss(0.0, 0.02) for _ in range(500)]
        out = var_cvar(rets)
        self.assertGreaterEqual(out["cvar_95"], out["var_95"])
        self.assertGreaterEqual(out["cvar_99"], out["var_99"])
        self.assertGreaterEqual(out["var_99"], out["var_95"])
        self.assertEqual(out["n"], 500)

    def test_normal_var_matches_theory(self):
        rng = random.Random(8)
        rets = [rng.gauss(0.0, 0.01) for _ in range(20000)]
        out = var_cvar(rets)
        self.assertAlmostEqual(out["var_95"], 0.01645, delta=0.0006)
        # Normal ES at 95% = sigma * pdf(1.645) / 0.05 = 2.063 sigma
        self.assertAlmostEqual(out["cvar_95"], 0.02063, delta=0.0008)

    def test_all_gains_has_no_loss(self):
        out = var_cvar([0.01] * 30)
        self.assertEqual(out["var_95"], 0.0)
        self.assertEqual(out["cvar_95"], 0.0)

    def test_cvar_averages_only_the_tail_fraction(self):
        # 99 flat days and one -50% day: the worst 5% average is 10%.
        rets = [0.0] * 99 + [-0.5]
        self.assertAlmostEqual(var_cvar(rets)["cvar_95"], 0.10, places=9)
        # 99%: tail of exactly one day.
        self.assertAlmostEqual(var_cvar(rets)["cvar_99"], 0.50, places=9)

    def test_too_few_or_bad_samples(self):
        self.assertIsNone(var_cvar([0.01] * 19))
        self.assertIsNone(var_cvar([0.01] * 30 + [float("nan")]))


class ShockTest(unittest.TestCase):
    def setUp(self):
        self.bars = [bar(i, 100.0) for i in range(10)]

    def test_permanent_crash_scales_everything_after(self):
        out = apply_shock(self.bars, at=4, pct=-0.2)
        self.assertEqual(out[3], self.bars[3])
        self.assertAlmostEqual(out[4].open, 100.0)  # crash happens inside the bar
        self.assertAlmostEqual(out[4].low, min(self.bars[4].low * 0.8, 80.0))
        self.assertAlmostEqual(out[4].close, 80.0)
        self.assertAlmostEqual(out[9].close, 80.0)

    def test_flash_crash_recovers(self):
        out = apply_shock(self.bars, at=4, pct=-0.3, recover_after_ms=2 * HOUR)
        self.assertAlmostEqual(out[5].close, 70.0)
        self.assertAlmostEqual(out[6].close, 100.0)
        self.assertAlmostEqual(out[9].close, 100.0)

    def test_pump_raises_high(self):
        out = apply_shock(self.bars, at=4, pct=0.3)
        self.assertAlmostEqual(out[4].high, max(self.bars[4].high * 1.3, 130.0))
        self.assertAlmostEqual(out[4].close, 130.0)

    def test_recovery_is_measured_in_time_not_bars(self):
        quarter = [Bar(i * 900_000, 100.0, 100.1, 99.9, 100.0, 1.0) for i in range(200)]
        out = apply_shock(quarter, at=4, pct=-0.3, recover_after_ms=24 * HOUR)
        # 24 h of 15-minute bars = 96 bars shocked (4..99), back at 100.
        self.assertAlmostEqual(out[99].close, 70.0)
        self.assertAlmostEqual(out[100].close, 100.0)

    def test_input_is_not_mutated(self):
        before = list(self.bars)
        apply_shock(self.bars, at=2, pct=-0.5)
        self.assertEqual(self.bars, before)

    def test_bad_index(self):
        with self.assertRaises(ValueError):
            apply_shock(self.bars, at=10, pct=-0.2)


class StressTest(unittest.TestCase):
    def _trend_bars(self, n=200):
        return [bar(i, 100.0 * (1.002**i)) for i in range(n)]

    def _cfg(self, instrument="futures", leverage=5):
        return StrategyConfig(
            ema_fast=3,
            ema_slow=8,
            adx_period=5,
            adx_threshold=0.0,
            mode="long_only",
            instrument=instrument,
            leverage=leverage,
            taker_fee_bps=0.0,
            slippage_bps=0.0,
            initial_equity=10000.0,
        )

    def test_crash_hurts_a_levered_long_and_can_liquidate(self):
        out = stress_test(self._trend_bars(), self._cfg(), funding=None)
        by_name = {s["scenario"]: s for s in out["scenarios"]}
        base = out["base_return_pct"]
        crash = by_name["crash_-35pct"]
        self.assertLess(crash["return_pct"], base)
        self.assertGreaterEqual(crash["liquidations"], 1)
        self.assertGreater(crash["max_drawdown_pct"], 30.0)

    def test_spot_crash_loss_is_bounded_by_the_move(self):
        out = stress_test(self._trend_bars(), self._cfg("spot", 1), funding=None)
        crash = {s["scenario"]: s for s in out["scenarios"]}["crash_-20pct"]
        self.assertEqual(crash["liquidations"], 0)
        self.assertGreater(crash["return_pct"], -25.0)

    def test_custom_scenarios_and_names(self):
        sc = [Scenario("tiny", -0.01)]
        out = stress_test(self._trend_bars(), self._cfg(), None, scenarios=sc)
        self.assertEqual([s["scenario"] for s in out["scenarios"]], ["tiny"])

    def test_default_scenarios_cover_crash_flash_and_pump(self):
        names = {s.name for s in DEFAULT_SCENARIOS}
        self.assertTrue({"crash_-20pct", "crash_-35pct", "flash_-30pct_24h", "pump_+30pct"} <= names)

    def test_shock_lands_while_in_position(self):
        out = stress_test(self._trend_bars(), self._cfg("spot", 1), funding=None)
        self.assertTrue(out["in_position"])
        crash = {s["scenario"]: s for s in out["scenarios"]}["crash_-20pct"]
        self.assertLess(crash["return_pct"], out["base_return_pct"])

    def test_no_position_means_no_scenarios(self):
        flat = [bar(i, 100.0) for i in range(50)]
        cfg = self._cfg("spot", 1)
        cfg = StrategyConfig(**{**cfg.__dict__, "adx_threshold": 101.0})
        out = stress_test(flat, cfg, funding=None)
        self.assertFalse(out["in_position"])
        self.assertEqual(out["scenarios"], [])

    def test_trade_closing_at_last_bar_close_counts_as_held(self):
        # Rise then end of data: the only position is open on the last bars.
        bars = [bar(i, 100.0) for i in range(30)] + [bar(30 + i, 100.0 * 1.01 ** (i + 1)) for i in range(6)]
        out = stress_test(bars, self._cfg("spot", 1), funding=None, at_fraction=1.0)
        self.assertTrue(out["in_position"])

    def test_flash_crash_flags_a_window_that_ends_before_recovery(self):
        out = stress_test(self._trend_bars(30), self._cfg("spot", 1), funding=None, at_fraction=0.9)
        flash = {s["scenario"]: s for s in out["scenarios"]}["flash_-30pct_24h"]
        self.assertFalse(flash["recovery_observed"])
        crash = {s["scenario"]: s for s in out["scenarios"]}["crash_-20pct"]
        self.assertIsNone(crash["recovery_observed"])

    def test_too_short_window(self):
        self.assertIsNone(stress_test(self._trend_bars(3), self._cfg(), None))


class RiskOfRuinTest(unittest.TestCase):
    def test_ruin_probability_from_bootstrap(self):
        out = trade_bootstrap([-0.2, 0.05] * 5, n_sims=500, seed=1, dd_limit_pct=25.0, ruin_floor_pct=50.0)
        self.assertGreater(out["prob_ruin"], 0.0)
        self.assertEqual(out["ruin_floor_pct"], 50.0)
        safe = trade_bootstrap([0.01, 0.02], n_sims=100, seed=1, dd_limit_pct=25.0, ruin_floor_pct=50.0)
        self.assertEqual(safe["prob_ruin"], 0.0)

    def test_certain_ruin(self):
        out = trade_bootstrap([-0.6, -0.6], n_sims=50, seed=0, dd_limit_pct=25.0, ruin_floor_pct=50.0)
        self.assertEqual(out["prob_ruin"], 1.0)


if __name__ == "__main__":
    unittest.main()
