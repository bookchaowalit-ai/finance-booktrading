#!/usr/bin/env python3
"""Stdlib unittest suite for walk_forward.py. No network, no pytest."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data import load_csv, save_csv, save_funding_csv  # noqa: E402
from fixtures import generate_bars, generate_funding  # noqa: E402
from futures_backtest import Bar, StrategyConfig, run_backtest  # noqa: E402
from walk_forward import (  # noqa: E402
    RiskGateConfig,
    WalkForwardConfig,
    build_grid,
    evaluate_gate,
    make_windows,
    run_walk_forward,
    select_variant,
    write_reports,
)

TRADING = Path(__file__).resolve().parents[1]
FIXTURE = TRADING / "fixtures" / "sample_1h.csv"
FUNDING_FIXTURE = TRADING / "fixtures" / "sample_funding.csv"


def small_grid(wf):
    return build_grid(
        wf,
        ema_pairs=[(9, 21), (12, 26)],
        adx_thresholds=[20.0],
        modes=["long_only"],
        instruments=[("spot", 1), ("futures", 2)],
    )


class WindowTest(unittest.TestCase):
    def test_window_count_matches_formula(self):
        wf = WalkForwardConfig(train_bars=2160, test_bars=720, step_bars=720)
        windows = make_windows(9000, wf)
        expected = (9000 - 2160 - 720) // 720 + 1
        self.assertEqual(len(windows), expected)  # 9
        for trs, tre, ts, te in windows:
            self.assertEqual(tre - trs, 2160)
            self.assertEqual(te - ts, 720)
            self.assertEqual(tre, ts)  # no overlap, no gap
        # consecutive windows slide by step
        self.assertEqual(windows[1][0] - windows[0][0], 720)

    def test_too_little_data_yields_no_windows(self):
        wf = WalkForwardConfig(train_bars=100, test_bars=50, step_bars=50)
        self.assertEqual(make_windows(149, wf), [])


class NoLookAheadTest(unittest.TestCase):
    """Truncating the series must not change anything up to the cut: future
    data cannot alter past trades or past equity."""

    def test_truncated_run_matches_full_run_prefix(self):
        bars = load_csv(FIXTURE)
        k = 5000
        cfg = StrategyConfig(
            ema_fast=12,
            ema_slow=26,
            adx_threshold=25.0,
            mode="long_short",
            instrument="futures",
            leverage=2,
        )
        full = run_backtest(bars, cfg)
        part = run_backtest(bars[:k], cfg)
        # equity curve: one initial point plus one per bar -> k+1 entries
        self.assertEqual(len(part.equity_curve), k + 1)
        self.assertEqual(part.equity_curve, full.equity_curve[: k + 1])
        # trades that closed strictly before the final truncated bar must be
        # an exact prefix of the full run's trades (a trade still open at
        # the cut closes as end_of_data, which is not a look-ahead issue)
        cutoff = bars[k - 1].open_time_ms
        closed = [t for t in part.trades if t.exit_time_ms < cutoff]
        self.assertEqual(closed, full.trades[: len(closed)])
        self.assertGreater(len(closed), 0)


class NoParameterLeakageTest(unittest.TestCase):
    """In select mode the test slice must be invisible to selection."""

    def setUp(self):
        self.bars = load_csv(FIXTURE)[:2000]
        self.wf = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=200)
        self.grid = small_grid(self.wf)

    def test_mutating_only_test_slice_keeps_selection(self):
        report_a = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="select", grid=self.grid
        )
        selections_a = report_a["variants"][0]["selections"]

        # bars [1800:2000) belong to the last window's TEST slice only:
        # train slices are [s, s+400) for s in 0..1400 -> union [0,1800).
        mutated = list(self.bars)
        for i in range(1800, 2000):
            b = mutated[i]
            mutated[i] = Bar(
                b.open_time_ms,
                b.open * 2.0,
                b.high * 2.0,
                b.low * 2.0,
                b.close * 2.0,
                b.volume,
            )
        report_b = run_walk_forward(
            mutated, self.wf, RiskGateConfig(), mode="select", grid=self.grid
        )
        selections_b = report_b["variants"][0]["selections"]
        self.assertEqual(selections_a, selections_b)

    def test_selection_uses_exactly_the_train_slice(self):
        windows = make_windows(len(self.bars), self.wf)
        report = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="select", grid=self.grid
        )
        selections = report["variants"][0]["selections"]
        self.assertEqual(len(selections), len(windows))
        for (trs, tre, _, _), name in zip(windows, selections):
            # calling select_variant with ONLY the train slice must
            # reproduce the recorded selection for that window
            chosen = select_variant(self.bars[trs:tre], self.grid, None)
            self.assertEqual(chosen.name, name)


class RiskGateTest(unittest.TestCase):
    def row(self, **kw):
        base = {
            "median_window_return_pct": 5.0,
            "max_drawdown_pct": 10.0,
            "sharpe": 1.0,
            "pct_profitable_windows": 60.0,
        }
        base.update(kw)
        return base

    def test_losing_variant_fails_with_correct_reasons(self):
        gate = RiskGateConfig()
        baseline = self.row(median_window_return_pct=3.0)
        bad = self.row(
            median_window_return_pct=1.0,  # below baseline
            max_drawdown_pct=30.0,  # above 25 limit
            sharpe=-0.5,  # below 0
            pct_profitable_windows=20.0,
        )  # below 40
        verdict = evaluate_gate(bad, baseline, gate)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertEqual(len(verdict["reasons"]), 4)
        text = " ".join(verdict["reasons"])
        self.assertIn("does not beat spot baseline", text)
        self.assertIn("max drawdown", text)
        self.assertIn("sharpe", text)
        self.assertIn("profitable windows", text)

    def test_good_variant_passes(self):
        verdict = evaluate_gate(
            self.row(), self.row(median_window_return_pct=3.0), RiskGateConfig()
        )
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertEqual(verdict["reasons"], [])

    def test_gate_overrides(self):
        baseline = self.row(median_window_return_pct=3.0)
        variant = self.row(median_window_return_pct=1.0, max_drawdown_pct=30.0)
        relaxed = RiskGateConfig(max_drawdown_pct=50.0, must_beat_spot=False)
        verdict = evaluate_gate(variant, baseline, relaxed)
        self.assertEqual(verdict["verdict"], "PASS")

    def test_spot_baseline_always_present(self):
        bars = load_csv(FIXTURE)[:2000]
        wf = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=200)
        for mode in ("fixed", "select"):
            report = run_walk_forward(
                bars, wf, RiskGateConfig(), mode=mode, grid=small_grid(wf)
            )
            self.assertEqual(
                report["baseline"]["name"], "spot-buy-and-hold-after-costs"
            )
            self.assertGreater(report["num_windows"], 0)
            for v in report["variants"]:
                self.assertIn(v["gate"]["verdict"], ("PASS", "FAIL"))


class SignificanceInReportTest(unittest.TestCase):
    def setUp(self):
        self.bars = load_csv(FIXTURE)[:2000]
        self.wf = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=200)

    def test_every_row_reports_significance_and_deflated_sharpe(self):
        for mode in ("fixed", "select"):
            report = run_walk_forward(
                self.bars, self.wf, RiskGateConfig(), mode=mode, grid=small_grid(self.wf)
            )
            expected_trials = len(small_grid(self.wf)) if mode == "fixed" else 1
            self.assertLessEqual(report["num_trials"], expected_trials)
            self.assertGreaterEqual(report["num_trials"], 1)
            self.assertIn("significance", report["baseline"])
            for v in report["variants"]:
                sig = v["significance"]
                self.assertEqual(sig["n"], report["num_windows"])  # step == test
                self.assertGreaterEqual(sig["p_value"], 0.0)
                self.assertLessEqual(sig["p_value"], 1.0)
                dsr = v["deflated_sharpe"]
                self.assertEqual(dsr["num_trials"], report["num_trials"])
                # Deflating for several trials never raises the probability.
                self.assertLessEqual(dsr["probability"], dsr["psr_vs_zero"] + 1e-12)

    def test_overlapping_windows_are_not_counted_as_independent(self):
        # step < test: windows share bars; significance must use only
        # non-overlapping windows, so a smaller step cannot shrink p.
        wf_dense = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=20)
        dense = run_walk_forward(
            self.bars, wf_dense, RiskGateConfig(), mode="fixed", grid=small_grid(wf_dense)
        )
        sparse = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="fixed", grid=small_grid(self.wf)
        )
        self.assertGreater(dense["num_windows"], sparse["num_windows"])
        for d, sp in zip(dense["variants"], sparse["variants"], strict=True):
            self.assertEqual(d["significance"]["n"], sp["significance"]["n"])
            self.assertEqual(d["significance_window_stride"], 10)
            self.assertAlmostEqual(d["significance"]["p_value"], sp["significance"]["p_value"])

    def _gate(self, **kw):
        base = dict(
            max_drawdown_pct=100.0,
            min_sharpe=-100.0,
            min_profitable_windows_pct=0.0,
            must_beat_spot=False,
            max_p_value=0.05,
            min_deflated_sharpe_prob=0.5,
        )
        base.update(kw)
        return RiskGateConfig(**base)

    def _row(self, rets, prob=0.99):
        from significance import summarize

        return {
            "median_window_return_pct": 5.0,
            "max_drawdown_pct": 1.0,
            "sharpe": 1.0,
            "pct_profitable_windows": 100.0,
            "significance": summarize(rets, 12, n_boot=50, seed=0),
            "deflated_sharpe": {"probability": prob},
        }

    def test_gate_fails_closed_on_invalid_statistics(self):
        baseline = self._row([0.0] * 12)
        row = self._row([0.01, float("nan")] * 6, prob=float("nan"))
        verdict = evaluate_gate(row, baseline, self._gate())
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("significance unavailable", "; ".join(verdict["reasons"]))

    def test_gate_requires_a_positive_mean(self):
        baseline = self._row([0.0] * 12)
        row = self._row([-0.01 - 1e-4 * i for i in range(12)])
        verdict = evaluate_gate(row, baseline, self._gate(min_deflated_sharpe_prob=None))
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("not positive", "; ".join(verdict["reasons"]))

    def test_gate_refuses_too_few_windows(self):
        baseline = self._row([0.0] * 12)
        row = self._row([0.01, 0.02])
        verdict = evaluate_gate(row, baseline, self._gate(max_p_value=None))
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("too few", "; ".join(verdict["reasons"]))

    def test_duplicate_variants_do_not_add_trials(self):
        # spot long_only and long_short trade the same (spot cannot short).
        wf = self.wf
        grid = build_grid(
            wf,
            ema_pairs=[(9, 21)],
            adx_thresholds=[20.0],
            modes=["long_only", "long_short"],
            instruments=[("spot", 1)],
        )
        report = run_walk_forward(self.bars, wf, RiskGateConfig(), mode="fixed", grid=grid)
        self.assertEqual(report["grid_size"], 2)
        self.assertEqual(report["num_trials"], 1)

    def test_rows_carry_monte_carlo_drawdown(self):
        report = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="select", grid=small_grid(self.wf)
        )
        mc = report["variants"][0]["monte_carlo"]
        if mc is not None:
            self.assertIn("p95", mc["drawdown_pct"])
            self.assertEqual(mc["dd_limit_pct"], RiskGateConfig().max_drawdown_pct)

    def test_rows_carry_tail_risk_and_stress(self):
        for mode in ("fixed", "select"):
            report = run_walk_forward(
                self.bars, self.wf, RiskGateConfig(), mode=mode, grid=small_grid(self.wf)
            )
            self.assertIn("var_cvar", report["baseline"])
            for v in report["variants"]:
                st = v["stress"]
                self.assertIsNotNone(st)
                if not st["in_position"]:
                    continue
                self.assertEqual(
                    [x["scenario"] for x in st["scenarios"]],
                    ["crash_-20pct", "crash_-35pct", "flash_-30pct_24h", "pump_+30pct"],
                )
                vc = v["var_cvar"]
                if vc is not None:
                    self.assertGreaterEqual(vc["cvar_95"], vc["var_95"])
                mc = v["monte_carlo"]
                if mc is not None:
                    self.assertIn("prob_ruin", mc)

    def test_trade_returns_use_equity_before_each_trade(self):
        from futures_backtest import Trade
        from walk_forward import trade_returns

        def tr(pnl):
            return Trade(0, 1, "long", 1.0, 1.0, 1.0, pnl, 0.0, 0.0, "signal_exit")

        rows = [{"trades": [tr(100.0), tr(-100.0)]}]
        rets = trade_returns(rows, 100.0)
        self.assertAlmostEqual(rets[0], 1.0)
        self.assertAlmostEqual(rets[1], -0.5)

    def test_monte_carlo_ignores_overlapping_windows(self):
        wf_dense = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=20)
        dense = run_walk_forward(self.bars, wf_dense, RiskGateConfig(), mode="fixed", grid=small_grid(wf_dense))
        sparse = run_walk_forward(self.bars, self.wf, RiskGateConfig(), mode="fixed", grid=small_grid(self.wf))
        for d, sp in zip(dense["variants"], sparse["variants"], strict=True):
            if d["monte_carlo"] and sp["monte_carlo"]:
                self.assertEqual(d["monte_carlo"]["num_trades"], sp["monte_carlo"]["num_trades"])

    def test_dsr_gate_uses_effective_sample_size(self):
        from significance import deflated_sharpe

        regimes = [0.02, 0.015, 0.03, 0.01, 0.025]
        rets = [r + 1e-6 * i for r in regimes for i in range(8)]
        row = self._row(rets)
        row["deflated_sharpe"] = deflated_sharpe(rets, [0.5], effective_n=row["significance"]["effective_n"])
        baseline = self._row([0.0] * 12)
        verdict = evaluate_gate(row, baseline, self._gate(max_p_value=None, min_deflated_sharpe_prob=0.95))
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("too few", "; ".join(verdict["reasons"]))

    def test_monte_carlo_uses_each_variants_own_equity(self):
        from futures_backtest import Trade
        from walk_forward import trade_returns

        t = Trade(0, 1, "long", 1.0, 1.0, 1.0, 100.0, 0.0, 0.0, "signal_exit")
        rows = [{"trades": [t], "initial_equity": 1000.0}]
        self.assertAlmostEqual(trade_returns(rows, 10000.0)[0], 0.1)

    def test_dsr_only_gate_still_requires_positive_mean(self):
        from significance import deflated_sharpe

        rets = [-0.01 - 1e-4 * i for i in range(12)]
        row = self._row(rets)
        row["deflated_sharpe"] = {"probability": 0.99}
        verdict = evaluate_gate(row, self._row([0.0] * 12), self._gate(max_p_value=None, min_deflated_sharpe_prob=0.5))
        self.assertIn("not positive", "; ".join(verdict["reasons"]))

    def test_rows_carry_regime_breakdown(self):
        for mode in ("fixed", "select"):
            report = run_walk_forward(
                self.bars, self.wf, RiskGateConfig(), mode=mode, grid=small_grid(self.wf)
            )
            self.assertEqual(len(report["window_regimes"]), report["num_windows"])
            for v in [report["baseline"], *report["variants"]]:
                total = sum(g["windows"] for g in v["by_regime"].values())
                self.assertEqual(total, report["num_windows"])
                self.assertTrue(set(v["by_regime"]) <= {"bull", "bear", "range", "crash", "unlabelled"})

    def test_baseline_window_return_is_after_the_exit_cost(self):
        from walk_forward import buy_and_hold

        flat = [Bar(i * 3_600_000, 100.0, 100.0, 100.0, 100.0, 1.0) for i in range(48)]
        trades, curve, metrics = buy_and_hold(flat, self.wf)
        t = trades[0]
        self.assertAlmostEqual(curve[-1][1], self.wf.initial_equity + t.pnl - t.fees)
        self.assertLess(metrics["total_return_pct"], 0.0)

    def test_invalid_trials_are_excluded_from_the_dsr_benchmark(self):
        report = run_walk_forward(self.bars, self.wf, RiskGateConfig(), mode="fixed", grid=small_grid(self.wf))
        self.assertEqual(report["excluded_trials"], 0)

    def test_infinite_returns_do_not_crash_and_fail_the_gate(self):
        import walk_forward as wfm

        real = wfm.run_backtest

        def broken(bars, cfg, funding=None):
            res = real(bars, cfg, funding)
            if cfg.instrument == "futures":
                res.metrics["total_return_pct"] = float("inf") if bars[0].open_time_ms % 2 == 0 else float("-inf")
            return res

        wfm.run_backtest = broken
        try:
            for mode in ("fixed", "select"):
                gate = self._gate(max_p_value=0.05, min_deflated_sharpe_prob=0.5)
                report = run_walk_forward(self.bars, self.wf, gate, mode=mode, grid=small_grid(self.wf))
                for v in report["variants"]:
                    if not v["significance"]["valid"]:
                        self.assertIsNone(v["deflated_sharpe"])
                        self.assertEqual(v["gate"]["verdict"], "FAIL")
        finally:
            wfm.run_backtest = real

    def test_single_bar_daily_windows_still_count(self):
        day = 86_400_000
        bars = [Bar(i * day, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, 1.0) for i in range(60)]
        wf = WalkForwardConfig(train_bars=20, test_bars=1, step_bars=1)
        grid = build_grid(wf, ema_pairs=[(3, 8)], adx_thresholds=[0.0], modes=["long_only"], instruments=[("spot", 1)])
        report = run_walk_forward(bars, wf, RiskGateConfig(), mode="fixed", grid=grid)
        self.assertIsNotNone(report["baseline"]["var_cvar"])

    def test_nan_in_a_skipped_window_still_invalidates_significance(self):
        from walk_forward import _significance

        rows = [{"metrics": {"total_return_pct": 1.0 + 0.1 * i}} for i in range(24)]
        rows[-1]["metrics"]["total_return_pct"] = float("nan")
        sig = _significance(rows, 2, 12)  # stride 2 skips the last window
        self.assertFalse(sig["valid"])
        self.assertIsNone(sig["p_value"])

    def test_dsr_benchmark_drops_variants_invalid_in_skipped_windows(self):
        import walk_forward as wfm

        real = wfm.run_backtest
        wf_dense = WalkForwardConfig(train_bars=400, test_bars=200, step_bars=100)
        first_skipped = {"done": False}

        def broken(bars, cfg, funding=None):
            res = real(bars, cfg, funding)
            # NaN only in the second window (index 1), which stride 2 skips.
            if cfg.instrument == "futures" and bars[0].open_time_ms == self.bars[500].open_time_ms:
                res.metrics["total_return_pct"] = float("nan")
                first_skipped["done"] = True
            return res

        wfm.run_backtest = broken
        try:
            report = run_walk_forward(self.bars, wf_dense, RiskGateConfig(), mode="fixed", grid=small_grid(wf_dense))
        finally:
            wfm.run_backtest = real
        self.assertTrue(first_skipped["done"])
        self.assertEqual(report["excluded_trials"], 2)  # both futures variants

    def test_rows_carry_expectancy_and_attribution(self):
        for mode in ("fixed", "select"):
            report = run_walk_forward(self.bars, self.wf, RiskGateConfig(), mode=mode, grid=small_grid(self.wf))
            for v in [report["baseline"], *report["variants"]]:
                a = v["attribution"]
                t = a["totals"]
                self.assertAlmostEqual(
                    t["net"], t["gross"] - t["slippage"] - t["fees"] - t["funding"] + t["liquidation_cap"], places=6
                )
                self.assertAlmostEqual(sum(g["net"] for g in a["by_side"].values()), t["net"], places=6)
                self.assertEqual(a["expectancy"]["trades"], t["trades"])
            if mode == "select":
                choice = report["variants"][0]["attribution"]["by_chosen_variant"]
                self.assertEqual(sum(g["windows"] for g in choice.values()), report["num_windows"])

    def test_json_report_is_strict_json(self):
        import json

        report = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="fixed", grid=small_grid(self.wf)
        )
        report["variants"][0]["significance"]["t_stat"] = float("inf")
        report["variants"][0]["significance"]["p_value"] = float("nan")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.json"
            write_reports(report, json_path=path)
            text = path.read_text()

        def refuse(token):
            raise ValueError(token)

        loaded = json.loads(text, parse_constant=refuse)
        self.assertEqual(loaded["variants"][0]["significance"]["t_stat"], "Infinity")
        self.assertIsNone(loaded["variants"][0]["significance"]["p_value"])

    def test_significance_checks_are_off_by_default(self):
        default = run_walk_forward(
            self.bars, self.wf, RiskGateConfig(), mode="fixed", grid=small_grid(self.wf)
        )
        for v in default["variants"]:
            for reason in v["gate"]["reasons"]:
                self.assertNotIn("significant", reason)
                self.assertNotIn("deflated", reason)

    def test_strict_significance_gate_fails_unproven_variants(self):
        strict = RiskGateConfig(
            max_drawdown_pct=100.0,
            min_sharpe=-100.0,
            min_profitable_windows_pct=0.0,
            must_beat_spot=False,
            max_p_value=1e-9,
            min_deflated_sharpe_prob=0.999999,
        )
        report = run_walk_forward(
            self.bars, self.wf, strict, mode="select", grid=small_grid(self.wf)
        )
        v = report["variants"][0]
        self.assertEqual(v["gate"]["verdict"], "FAIL")
        joined = "; ".join(v["gate"]["reasons"])
        self.assertIn("not significant", joined)
        self.assertIn("deflated Sharpe probability", joined)


class FixtureReproducibilityTest(unittest.TestCase):
    def test_regeneration_matches_committed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            bar_path = Path(tmp) / "bars.csv"
            fund_path = Path(tmp) / "funding.csv"
            save_csv(bar_path, generate_bars())
            save_funding_csv(fund_path, generate_funding())
            self.assertEqual(bar_path.read_bytes(), FIXTURE.read_bytes())
            self.assertEqual(fund_path.read_bytes(), FUNDING_FIXTURE.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
