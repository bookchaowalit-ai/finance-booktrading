"""Checks of models.py against closed forms, published values and brute force. No network."""

from __future__ import annotations

import json
import math
import random
import sys
import unittest
from itertools import pairwise
from pathlib import Path

DESK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DESK), str(DESK.parent)]

import models as mm  # noqa: E402


def noise(seed: int, n: int, sd: float = 0.01, mean: float = 0.0) -> list[float]:
    rng = random.Random(seed)
    return [rng.gauss(mean, sd) for _ in range(n)]


class EvidenceTest(unittest.TestCase):
    def test_pbo_low_for_a_real_edge_and_near_half_for_noise(self):
        edge = [noise(k, 1000) for k in range(9)] + [noise(99, 1000, mean=0.004)]
        self.assertEqual(mm.pbo_cscv(edge)["pbo"], 0.0)
        many = [mm.pbo_cscv([noise(100 * s + k, 500) for k in range(8)])["pbo"] for s in range(20)]
        self.assertAlmostEqual(sum(many) / len(many), 0.5, delta=0.12)
        self.assertEqual(mm.pbo_cscv(edge)["splits"], math.comb(10, 5))

    def test_pbo_of_identical_variants_is_not_flattering(self):
        self.assertEqual(mm.pbo_cscv([noise(1, 200)] * 3)["pbo"], 1.0)

    def test_pbo_rejects_bad_input(self):
        self.assertRaises(ValueError, mm.pbo_cscv, [noise(1, 100)])
        self.assertRaises(ValueError, mm.pbo_cscv, [noise(1, 100), noise(2, 99)])

    def test_bootstrap_block_length_and_interval(self):
        rng = random.Random(1)
        ix = mm.stationary_bootstrap(20_000, 10, rng)
        jumps = sum((b - a) % 20_000 != 1 for a, b in pairwise(ix))
        self.assertAlmostEqual(20_000 / jumps, 10, delta=0.8)
        x = noise(5, 400, 1.0)
        lo, hi = mm.bootstrap_ci(lambda i: sum(x[j] for j in i) / len(i), 400, 1, 2000)
        self.assertAlmostEqual(hi - lo, 2 * 1.96 / 20, delta=0.03)


COV = [[0.04, 0.006, 0.0], [0.006, 0.09, 0.01], [0.0, 0.01, 0.16]]


class PortfolioTest(unittest.TestCase):
    def test_ledoit_wolf_shrinks_more_with_less_data(self):
        few, many = ([noise(k, n) for k in range(5)] for n in (30, 3000))
        (_, a), (s, _) = mm.ledoit_wolf(few), mm.ledoit_wolf(many)
        self.assertGreater(a, 0.5)
        self.assertAlmostEqual(sum(s[i][i] for i in range(5)), sum(mm.covariance(many)[i][i] for i in range(5)))
        scaled = [[x * (k + 1) for x in noise(k, 3000)] for k in range(5)]
        self.assertLess(mm.ledoit_wolf(scaled)[1], 0.05)

    def test_min_variance_two_assets_closed_form(self):
        w = mm.min_variance([[0.04, 0.01], [0.01, 0.09]])
        self.assertAlmostEqual(w[0], (0.09 - 0.01) / (0.04 + 0.09 - 0.02))
        self.assertAlmostEqual(sum(w), 1.0)

    def test_equal_risk_contributions_are_equal(self):
        w = mm.equal_risk(COV)
        rc = [w[i] * sum(COV[i][j] * w[j] for j in range(3)) for i in range(3)]
        self.assertAlmostEqual(max(rc) / min(rc), 1.0, places=8)
        d = mm.equal_risk([[0.01, 0], [0, 0.04]])
        self.assertAlmostEqual(d[0], 2 / 3)

    def test_solve_reports_singular(self):
        self.assertRaises(ValueError, mm.solve, [[1, 1], [1, 1]], [1, 2])


class DynamicsTest(unittest.TestCase):
    def test_ewma_by_hand(self):
        self.assertAlmostEqual(mm.ewma_vol([0.01, 0.02], 0.9), math.sqrt(0.9 * 1e-4 + 0.1 * 4e-4))

    def test_har_recovers_its_coefficients(self):
        rng, rv, beta = random.Random(2), [1.0] * 22, [0.1, 0.4, 0.3, 0.2]
        for _ in range(6000):
            f = mm.har_features(rv, len(rv) - 1)
            rv.append(beta[0] + sum(b * x for b, x in zip(beta[1:], f, strict=True)) + rng.gauss(0, 0.05))
        fit = mm.har_fit(rv)
        self.assertAlmostEqual(fit[1], 0.4, delta=0.06)
        self.assertAlmostEqual(sum(fit[1:]), 0.9, delta=0.05)

    def test_half_life(self):
        x = [1.0]
        rng = random.Random(4)
        for _ in range(20_000):
            x.append(0.9 * x[-1] + rng.gauss(0, 1))
        self.assertAlmostEqual(mm.half_life(x), math.log(2) / -math.log(0.9), delta=0.6)
        self.assertIsNone(mm.half_life([1.1**i for i in range(30)]))


class ExecutionTest(unittest.TestCase):
    def test_corwin_schultz_recovers_a_simulated_spread(self):
        # Paper's design: a random walk seen through a constant spread; 390 trades a day, no overnight gap.
        rng, p, high, low, spread = random.Random(7), 0.0, [], [], 0.02
        for _ in range(3000):
            path = []
            for _ in range(390):
                p += rng.gauss(0, 0.01 / math.sqrt(390))
                path.append(p + rng.choice((-1, 1)) * spread / 2)
            high.append(math.exp(max(path)))
            low.append(math.exp(min(path)))
        self.assertAlmostEqual(mm.corwin_schultz(high, low), spread, delta=0.003)

    def test_impact_and_illiquidity(self):
        self.assertAlmostEqual(mm.sqrt_impact(1e6, 1e8, 0.03), 0.003)
        self.assertAlmostEqual(mm.amihud([0.01, -0.02, 0.5], [100, 100, 0]), 1.5e-4)

    def test_almgren_chriss(self):
        flat = mm.almgren_chriss(100, 4, 1, 0.1, 1.0, 0.0, 0.0)
        self.assertEqual(flat, [100, 75, 50, 25, 0])
        x = mm.almgren_chriss(100, 4, 1, 0.5, 1.0, 0.1, 2.0)
        k = math.acosh(1 + 2.0 * 0.25 / 0.95 / 2)
        for j, v in enumerate(x):
            self.assertAlmostEqual(v, 100 * math.sinh(k * (4 - j)) / math.sinh(k * 4))
        self.assertLess(x[1], 75)  # risk aversion sells earlier


class LossAndPricingTest(unittest.TestCase):
    def test_kelly(self):
        self.assertAlmostEqual(mm.kelly(0.10, 0.04), 2.5)
        self.assertEqual(mm.kelly(0.10, 0.04, 0.5, 1.0), 1.0)
        self.assertEqual(mm.kelly(-0.1, 0.04), 0.0)

    def test_driftless_drawdown_matches_simulation(self):
        rng, total = random.Random(3), 0.0
        for _ in range(400):
            x = peak = dd = 0.0
            for _ in range(2000):
                x += rng.gauss(0, 0.01)
                peak = max(peak, x)
                dd = max(dd, peak - x)
            total += dd
        self.assertAlmostEqual(total / 400 / mm.drift_free_max_drawdown(0.01, 2000), 1.0, delta=0.06)

    def test_cornish_fisher_is_normal_without_skew(self):
        self.assertAlmostEqual(mm.cornish_fisher_var(0, 1, 0, 0), 1.6448536, places=6)
        self.assertGreater(mm.cornish_fisher_var(0, 1, -1, 3), 1.6448536)

    def test_black_scholes_known_value_parity_and_greeks(self):
        c = mm.black_scholes(100, 100, 1, 0.05, 0.2)
        p = mm.black_scholes(100, 100, 1, 0.05, 0.2, call=False)
        self.assertAlmostEqual(c["price"], 10.4506, places=4)
        self.assertAlmostEqual(c["price"] - p["price"], 100 - 100 * math.exp(-0.05))
        h = 1e-4

        def f(s=100.0, t=1.0, r=0.05, v=0.2, call=True):
            return mm.black_scholes(s, 100, t, r, v, call)["price"]

        for call, g in ((True, c), (False, p)):
            self.assertAlmostEqual(g["delta"], (f(s=100 + h, call=call) - f(s=100 - h, call=call)) / 2 / h, places=5)
            self.assertAlmostEqual(g["vega"], (f(v=0.2 + h, call=call) - f(v=0.2 - h, call=call)) / 2 / h, places=4)
            self.assertAlmostEqual(g["theta"], -(f(t=1 + h, call=call) - f(t=1 - h, call=call)) / 2 / h, places=4)
            self.assertAlmostEqual(g["rho"], (f(r=0.05 + h, call=call) - f(r=0.05 - h, call=call)) / 2 / h, places=3)

    def test_implied_vol_round_trip(self):
        self.assertAlmostEqual(mm.implied_vol(10.450583572, 100, 100, 1, 0.05), 0.2, places=7)
        self.assertIsNone(mm.implied_vol(200, 100, 100, 1, 0.05))

    def test_carry(self):
        self.assertAlmostEqual(mm.carry_return(100, 110, 100, 110, 0.003), 0.002)


class RegistryTest(unittest.TestCase):
    def test_every_model_row_names_existing_code_and_tests(self):
        rows = json.loads((DESK / "registry/models.json").read_text())["models"]
        self.assertEqual([r["id"] for r in rows], [f"MM-{i:02d}" for i in range(1, len(rows) + 1)])
        source = Path(__file__).read_text() + (DESK.parent / "tests/significance_test.py").read_text()
        import significance

        for r in rows:
            for name in r["functions"]:
                self.assertTrue(hasattr(mm, name) or hasattr(significance, name), name)
            self.assertIn(f"def {r['test']}", source)
            self.assertIn(r["source_checked"], ("read", "summary", "not opened"))


if __name__ == "__main__":
    unittest.main()
