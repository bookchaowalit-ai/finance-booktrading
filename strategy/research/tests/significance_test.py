#!/usr/bin/env python3
"""Stdlib unittest suite for significance.py. No network, no pytest."""

from __future__ import annotations

import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from significance import (  # noqa: E402
    bootstrap_mean_pvalue,
    deflated_sharpe,
    expected_max_sharpe,
    probabilistic_sharpe,
    sharpe_ci,
    student_t_two_sided_p,
    summarize,
    t_test_mean,
    wilson_interval,
)


class StudentTTest(unittest.TestCase):
    def test_known_two_sided_p_values(self):
        # Reference values from standard t tables.
        self.assertAlmostEqual(student_t_two_sided_p(2.228139, 10), 0.05, places=4)
        self.assertAlmostEqual(student_t_two_sided_p(2.0, 10), 0.073388, places=5)
        self.assertAlmostEqual(student_t_two_sided_p(1.0, 1), 0.5, places=6)
        self.assertAlmostEqual(student_t_two_sided_p(0.0, 5), 1.0, places=9)

    def test_symmetric_in_t(self):
        self.assertAlmostEqual(student_t_two_sided_p(-1.7, 7), student_t_two_sided_p(1.7, 7), places=12)

    def test_large_df_approaches_normal(self):
        self.assertAlmostEqual(student_t_two_sided_p(1.959964, 100000), 0.05, places=3)


class TTestMeanTest(unittest.TestCase):
    def test_hand_computed_case(self):
        rets = [0.01, 0.02, -0.005, 0.015, 0.0]
        res = t_test_mean(rets)
        mean = sum(rets) / 5
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / 4)
        self.assertAlmostEqual(res["t_stat"], mean / (sd / math.sqrt(5)), places=12)
        self.assertEqual(res["df"], 4)
        self.assertAlmostEqual(res["p_value"], student_t_two_sided_p(res["t_stat"], 4), places=12)

    def test_too_few_samples_is_not_significant(self):
        self.assertEqual(t_test_mean([0.05])["p_value"], 1.0)
        self.assertEqual(t_test_mean([])["p_value"], 1.0)

    def test_zero_variance(self):
        self.assertEqual(t_test_mean([0.0, 0.0, 0.0])["p_value"], 1.0)
        self.assertEqual(t_test_mean([0.01, 0.01, 0.01])["p_value"], 0.0)

    def test_noise_is_rarely_significant(self):
        rng = random.Random(7)
        hits = 0
        for _ in range(400):
            rets = [rng.gauss(0.0, 0.01) for _ in range(30)]
            if t_test_mean(rets)["p_value"] < 0.05:
                hits += 1
        # Expected 5% false positives; allow sampling noise.
        self.assertLess(hits / 400, 0.09)


class BootstrapTest(unittest.TestCase):
    def test_deterministic_with_seed(self):
        rets = [0.01, -0.02, 0.03, 0.005, -0.001, 0.02] * 2
        a = bootstrap_mean_pvalue(rets, n_boot=500, seed=1)
        b = bootstrap_mean_pvalue(rets, n_boot=500, seed=1)
        self.assertEqual(a, b)

    def test_strong_edge_has_small_p(self):
        rng = random.Random(3)
        rets = [0.01 + rng.gauss(0.0, 0.002) for _ in range(40)]
        self.assertLess(bootstrap_mean_pvalue(rets, n_boot=1000, seed=2), 0.01)

    def test_too_few_samples_is_not_reported(self):
        # Two same-sign returns would always look significant; refuse instead.
        self.assertIsNone(bootstrap_mean_pvalue([0.1], n_boot=100, seed=0))
        self.assertIsNone(bootstrap_mean_pvalue([0.01, 0.02], n_boot=100, seed=0))
        self.assertIsNone(bootstrap_mean_pvalue([0.01] * 9, n_boot=100, seed=0))


class SharpeCITest(unittest.TestCase):
    def test_interval_contains_point_estimate(self):
        rng = random.Random(11)
        rets = [rng.gauss(0.001, 0.01) for _ in range(250)]
        ci = sharpe_ci(rets, periods_per_year=252)
        self.assertLess(ci["low"], ci["sharpe"])
        self.assertGreater(ci["high"], ci["sharpe"])

    def test_normal_returns_match_lo_formula(self):
        # For normal returns (skew 0, kurtosis 3) SE ~ sqrt((1 + SR^2/2) / (n-1)).
        rng = random.Random(5)
        rets = [rng.gauss(0.002, 0.01) for _ in range(5000)]
        ci = sharpe_ci(rets, periods_per_year=1)
        sr = ci["sharpe"]
        se_lo = math.sqrt((1 + sr * sr / 2) / (len(rets) - 1))
        self.assertAlmostEqual(ci["se"], se_lo, delta=se_lo * 0.05)

    def test_more_data_narrows_interval(self):
        rng = random.Random(9)
        small = [rng.gauss(0.001, 0.01) for _ in range(50)]
        large = small + [rng.gauss(0.001, 0.01) for _ in range(450)]
        w_small = sharpe_ci(small, 252)
        w_large = sharpe_ci(large, 252)
        self.assertGreater(w_small["high"] - w_small["low"], w_large["high"] - w_large["low"])

    def test_too_few_samples_returns_none(self):
        self.assertIsNone(sharpe_ci([0.01, 0.02], 252))


class WilsonTest(unittest.TestCase):
    def test_known_value(self):
        low, high = wilson_interval(8, 10)
        self.assertAlmostEqual(low, 0.4902, places=3)
        self.assertAlmostEqual(high, 0.9433, places=3)

    def test_empty(self):
        self.assertEqual(wilson_interval(0, 0), (0.0, 1.0))


class DeflatedSharpeTest(unittest.TestCase):
    def test_psr_half_at_benchmark(self):
        self.assertAlmostEqual(probabilistic_sharpe(0.2, 0.2, n=100, skew=0.0, kurtosis=3.0), 0.5, places=9)

    def test_expected_max_grows_with_trials(self):
        self.assertEqual(expected_max_sharpe([0.1]), 0.0)
        few = expected_max_sharpe([0.1, -0.1, 0.05, 0.0])
        trials = [0.1, -0.1, 0.05, 0.0] * 25
        many = expected_max_sharpe(trials)
        self.assertGreater(many, few)
        self.assertGreater(few, 0.0)

    def test_more_trials_deflate_the_same_result(self):
        rng = random.Random(21)
        rets = [rng.gauss(0.002, 0.01) for _ in range(200)]
        one = deflated_sharpe(rets, trial_sharpes=[0.2])
        trials = [rng.gauss(0.0, 0.07) for _ in range(50)]
        many = deflated_sharpe(rets, trial_sharpes=trials)
        self.assertGreater(one["probability"], many["probability"])
        self.assertEqual(many["num_trials"], 50)

    def test_lucky_best_of_noise_is_deflated(self):
        # Pick the best of 40 pure-noise strategies: raw PSR vs 0 looks good,
        # the deflated probability must not.
        rng = random.Random(4)
        series = [[rng.gauss(0.0, 0.01) for _ in range(60)] for _ in range(40)]
        sharpes = []
        for s in series:
            m = sum(s) / len(s)
            sd = math.sqrt(sum((x - m) ** 2 for x in s) / (len(s) - 1))
            sharpes.append(m / sd)
        best = series[sharpes.index(max(sharpes))]
        res = deflated_sharpe(best, trial_sharpes=sharpes)
        self.assertGreater(res["psr_vs_zero"], 0.9)
        self.assertLess(res["probability"], 0.9)


class RobustnessTest(unittest.TestCase):
    def test_non_finite_returns_are_invalid(self):
        out = summarize([0.01, float("nan"), 0.02], periods_per_year=12, n_boot=50, seed=0)
        self.assertFalse(out["valid"])
        self.assertIsNone(out["p_value"])

    def test_autocorrelated_regimes_raise_p(self):
        # 5 regimes, each repeating one return 8 windows in a row: the
        # windows are not independent, so the corrected p must be larger.
        regimes = [0.02, -0.005, 0.03, 0.01, -0.01]
        rets = [r + 1e-6 * i for r in regimes for i in range(8)]
        out = summarize(rets, periods_per_year=12, n_boot=50, seed=0)
        self.assertGreater(out["lag1_autocorr"], 0.5)
        self.assertLess(out["p_value_iid"], 0.05)
        self.assertGreater(out["p_value"], out["p_value_iid"])
        self.assertLess(out["effective_n"], out["n"])

    def test_autocorrelation_widens_sharpe_ci(self):
        regimes = [0.02, -0.005, 0.03, 0.01, -0.01]
        rets = [r + 1e-6 * i for r in regimes for i in range(8)]
        out = summarize(rets, periods_per_year=12, n_boot=50, seed=0)
        from significance import sharpe_ci

        iid = sharpe_ci(rets, 12)
        self.assertGreater(out["sharpe_ci"]["high"] - out["sharpe_ci"]["low"], iid["high"] - iid["low"])
        self.assertTrue(out["bootstrap_assumes_iid"])

    def test_negative_autocorrelation_is_not_rewarded(self):
        rets = [0.02, -0.01] * 10
        out = summarize(rets, periods_per_year=12, n_boot=50, seed=0)
        self.assertLess(out["lag1_autocorr"], 0.0)
        self.assertAlmostEqual(out["p_value"], out["p_value_iid"])


class ConstantSeriesTest(unittest.TestCase):
    def test_constant_returns_have_zero_sharpe_and_autocorr(self):
        from significance import lag1_autocorr, per_period_sharpe

        rets = [0.05] * 10
        self.assertEqual(per_period_sharpe(rets), 0.0)
        self.assertEqual(lag1_autocorr(rets), 0.0)


class SummarizeTest(unittest.TestCase):
    def test_summary_fields(self):
        rets = [0.01, -0.005, 0.02, 0.0, 0.012, -0.003]
        out = summarize(rets, periods_per_year=12, n_boot=200, seed=0)
        for key in (
            "n",
            "valid",
            "effective_n",
            "lag1_autocorr",
            "p_value_iid",
            "t_stat",
            "p_value",
            "bootstrap_p_value",
            "sharpe_ci",
            "win_rate",
            "win_rate_ci",
        ):
            self.assertIn(key, out)
        self.assertEqual(out["n"], 6)
        self.assertAlmostEqual(out["win_rate"], 3 / 6)
        self.assertIsNone(out["bootstrap_p_value"])


if __name__ == "__main__":
    unittest.main()
