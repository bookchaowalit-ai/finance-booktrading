#!/usr/bin/env python3
"""Stdlib unittest suite for regimes.py. No network, no pytest."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from futures_backtest import Bar  # noqa: E402
from regimes import (  # noqa: E402
    REGIMES,
    RegimeConfig,
    atr_percentile_regime,
    label_bars,
    regime_breakdown,
    window_regime,
)

HOUR = 3_600_000


def bars_from_closes(closes, spread=0.002):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        hi = max(prev, c) * (1 + spread)
        lo = min(prev, c) * (1 - spread)
        out.append(Bar(i * HOUR, prev, hi, lo, c, 1.0))
        prev = c
    return out


CFG = RegimeConfig(lookback_bars=10, trend_pct=10.0, crash_drawdown_pct=20.0)


class TrendLabelTest(unittest.TestCase):
    def test_warmup_is_unlabelled(self):
        labels = label_bars(bars_from_closes([100.0] * 15), CFG)
        self.assertEqual(labels[:10], [None] * 10)
        self.assertEqual(labels[10], "range")

    def test_bull_bear_range(self):
        up = label_bars(bars_from_closes([100.0 * 1.02**i for i in range(20)]), CFG)
        self.assertEqual(up[-1], "bull")
        down = label_bars(bars_from_closes([100.0 * 0.985**i for i in range(20)]), CFG)
        self.assertEqual(down[-1], "bear")
        flat = label_bars(bars_from_closes([100.0 + (i % 2) for i in range(20)]), CFG)
        self.assertEqual(flat[-1], "range")

    def test_crash_overrides_trend(self):
        # +30% run-up then a 25% fall from the high inside the lookback.
        closes = [100.0 * 1.03**i for i in range(10)] + [130.0, 97.0, 97.5]
        labels = label_bars(bars_from_closes(closes), CFG)
        self.assertEqual(labels[-1], "crash")

    def test_exact_threshold_moves_are_labelled(self):
        crash = label_bars(bars_from_closes([100.0] * 10 + [80.0]), CFG)
        self.assertEqual(crash[-1], "crash")
        bear = label_bars(bars_from_closes([100.0] * 10 + [90.0]), CFG)
        self.assertEqual(bear[-1], "bear")
        bull = label_bars(bars_from_closes([100.0] * 10 + [110.0]), CFG)
        self.assertEqual(bull[-1], "bull")

    def test_labels_never_look_ahead(self):
        closes = [100.0 * 1.01**i for i in range(30)]
        full = label_bars(bars_from_closes(closes), CFG)
        changed = closes[:20] + [c * 0.5 for c in closes[20:]]
        part = label_bars(bars_from_closes(changed), CFG)
        self.assertEqual(full[:20], part[:20])

    def test_matches_a_naive_rolling_max(self):
        import random

        rng = random.Random(2)
        closes = [100.0]
        for _ in range(400):
            closes.append(closes[-1] * (1 + rng.gauss(0, 0.03)))
        bars = bars_from_closes(closes)
        n = CFG.lookback_bars
        expected = []
        for i, c in enumerate(closes):
            if i < n:
                expected.append(None)
                continue
            hi = max(closes[i - n : i + 1])
            dd = (1 - c / hi) * 100
            ret = (c / closes[i - n] - 1) * 100
            expected.append("crash" if dd >= 20 else "bull" if ret >= 10 else "bear" if ret <= -10 else "range")
        self.assertEqual(label_bars(bars, CFG), expected)

    def test_labels_are_known_regimes(self):
        labels = label_bars(bars_from_closes([100.0 * (1 + 0.05 * ((i // 7) % 3 - 1)) for i in range(60)]), CFG)
        self.assertTrue(set(labels) - {None} <= set(REGIMES))


class WindowRegimeTest(unittest.TestCase):
    def test_majority(self):
        self.assertEqual(window_regime(["bull", "bull", "range"]), "bull")

    def test_tie_breaks_to_the_more_severe(self):
        self.assertEqual(window_regime(["bull", "crash"]), "crash")
        self.assertEqual(window_regime(["bull", "bear"]), "bear")

    def test_unlabelled(self):
        self.assertEqual(window_regime([None, None]), "unlabelled")


class BreakdownTest(unittest.TestCase):
    def test_groups_window_returns(self):
        out = regime_breakdown([1.0, -2.0, 3.0, -4.0], ["bull", "bear", "bull", "crash"])
        self.assertEqual(out["bull"]["windows"], 2)
        self.assertAlmostEqual(out["bull"]["mean_return_pct"], 2.0)
        self.assertAlmostEqual(out["bull"]["pct_profitable"], 100.0)
        self.assertEqual(out["crash"]["worst_return_pct"], -4.0)
        self.assertNotIn("range", out)

    def test_length_mismatch(self):
        with self.assertRaises(ValueError):
            regime_breakdown([1.0], ["bull", "bear"])


class AtrPercentileTest(unittest.TestCase):
    """Mirror of RealGridBot._detect_regime (ATR percentile of the last bar)."""

    def test_calm_then_spike_is_extreme(self):
        closes = [100.0] * 60
        bars = bars_from_closes(closes, spread=0.001)
        spike = Bar(bars[-1].open_time_ms + HOUR, 100.0, 110.0, 90.0, 100.0, 1.0)
        regime, pct = atr_percentile_regime([*bars, spike])
        self.assertEqual(regime, "extreme")
        self.assertGreaterEqual(pct, 90.0)

    def test_calming_market_is_low_vol(self):
        noisy = bars_from_closes([100.0 + (5 if i % 2 else -5) for i in range(40)], spread=0.02)
        calm = bars_from_closes([100.0] * 30, spread=0.0005)
        calm = [Bar(noisy[-1].open_time_ms + (i + 1) * HOUR, *b[1:]) for i, b in enumerate(calm)]
        regime, pct = atr_percentile_regime(noisy + calm)
        self.assertEqual(regime, "low_vol")
        self.assertLess(pct, 25.0)

    def test_75th_to_90th_percentile_is_high_vol(self):
        # Ranges widen for 88 bars then settle at 1.8: the latest ATR ranks
        # in the top quarter but below the 90th percentile (about 84th).
        widths = [0.5 + 1.5 * i / 88 if i <= 88 else 1.8 for i in range(100)]
        bars = [Bar(i * HOUR, 100.0, 100.0 + w, 100.0 - w, 100.0, 1.0) for i, w in enumerate(widths)]
        regime, pct = atr_percentile_regime(bars)
        self.assertTrue(75.0 <= pct < 90.0, pct)
        self.assertEqual(regime, "high_vol")

    def test_too_little_data_is_normal(self):
        self.assertEqual(atr_percentile_regime(bars_from_closes([100.0] * 10))[0], "normal")


if __name__ == "__main__":
    unittest.main()
