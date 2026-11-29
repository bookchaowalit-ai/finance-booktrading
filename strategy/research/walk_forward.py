#!/usr/bin/env python3
"""Phase 4 walk-forward strategy validator (read-only research tooling).

Proves — or disproves — whether an EMA/ADX futures strategy is consistent
out-of-sample (OOS) before leverage or real money is ever considered. This
tool places NO orders, uses NO credentials and gives NO investment advice.

Scheme: rolling [train][test] windows sliding by ``step`` over the bar
series. Two evaluation modes:

* ``fixed``  — every grid variant is evaluated on every test window.
* ``select`` — for each window the best variant is chosen ON THE TRAIN
  SLICE ONLY (by Sharpe; ties broken by lower max drawdown, then grid
  order) and the frozen variant is then evaluated on the test slice. The
  selection function receives only the train slice by construction, so the
  test slice cannot leak into parameter selection.

A spot buy-and-hold-after-costs baseline over the same test windows is
always included. The risk gate compares each variant against that baseline.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from attribution import attribute  # noqa: E402
from futures_backtest import (  # noqa: E402
    MS_PER_YEAR,
    Bar,
    StrategyConfig,
    Trade,
    compute_metrics,
    median_interval_ms,
    profit_factor,
    run_backtest,
    sharpe_ratio,
)
from monte_carlo import trade_bootstrap  # noqa: E402
from regimes import RegimeConfig, label_bars, regime_breakdown, window_regime  # noqa: E402
from risk_metrics import daily_returns, stress_test, var_cvar  # noqa: E402

# Risk of ruin (CR-12-09): equity falling below half of the start.
RUIN_FLOOR_PCT = 50.0
from significance import (  # noqa: E402
    MIN_GATE_SAMPLES,
    deflated_sharpe,
    per_period_sharpe,
    summarize,
)

DISCLAIMER = (
    "Research tooling only — not investment advice. Read-only: "
    "no exchange credentials, no order placement, no mainnet "
    "execution anywhere in this code."
)


@dataclass(frozen=True)
class WalkForwardConfig:
    train_bars: int = 2160  # ~90 days of 1h bars
    test_bars: int = 720  # ~30 days
    step_bars: int = 720
    initial_equity: float = 10000.0
    taker_fee_bps: float = 5.0
    slippage_bps: float = 2.0
    funding_rate_bps_per_8h: float = 1.0
    maintenance_margin_rate: float = 0.005


@dataclass(frozen=True)
class RiskGateConfig:
    max_drawdown_pct: float = 25.0
    min_sharpe: float = 0.0
    min_profitable_windows_pct: float = 40.0
    must_beat_spot: bool = True
    # Optional significance checks (CR-10-03 / CR-10-09); None = report only.
    max_p_value: float | None = None
    min_deflated_sharpe_prob: float | None = None


@dataclass(frozen=True)
class Variant:
    name: str
    cfg: StrategyConfig


# ---------------------------------------------------------------------------
# Windows and grid
# ---------------------------------------------------------------------------


def make_windows(
    n_bars: int, cfg: WalkForwardConfig
) -> list[tuple[int, int, int, int]]:
    """Return (train_start, train_end, test_start, test_end) index tuples."""
    windows = []
    start = 0
    while start + cfg.train_bars + cfg.test_bars <= n_bars:
        windows.append(
            (
                start,
                start + cfg.train_bars,
                start + cfg.train_bars,
                start + cfg.train_bars + cfg.test_bars,
            )
        )
        start += cfg.step_bars
    return windows


def default_grid(wf: WalkForwardConfig) -> list[Variant]:
    """Full default grid: 3 EMA pairs x 3 ADX thresholds x 2 modes x
    (spot, futures @ 1/2/3/5) = 90 variants."""
    return build_grid(
        wf,
        ema_pairs=[(9, 21), (12, 26), (20, 50)],
        adx_thresholds=[20.0, 25.0, 30.0],
        modes=["long_only", "long_short"],
        instruments=[
            ("spot", 1),
            ("futures", 1),
            ("futures", 2),
            ("futures", 3),
            ("futures", 5),
        ],
    )


def build_grid(
    wf: WalkForwardConfig, ema_pairs, adx_thresholds, modes, instruments
) -> list[Variant]:
    variants = []
    for ef, es in ema_pairs:
        for thr in adx_thresholds:
            for mode in modes:
                for instrument, lev in instruments:
                    suffix = f"x{lev}" if instrument == "futures" else ""
                    name = f"ema{ef}/{es}-adx{thr:g}-{mode}-{instrument}{suffix}"
                    variants.append(
                        Variant(
                            name,
                            StrategyConfig(
                                ema_fast=ef,
                                ema_slow=es,
                                adx_threshold=thr,
                                mode=mode,
                                instrument=instrument,
                                leverage=lev,
                                taker_fee_bps=wf.taker_fee_bps,
                                slippage_bps=wf.slippage_bps,
                                funding_rate_bps_per_8h=wf.funding_rate_bps_per_8h,
                                maintenance_margin_rate=wf.maintenance_margin_rate,
                                initial_equity=wf.initial_equity,
                            ),
                        )
                    )
    return variants


# ---------------------------------------------------------------------------
# Spot buy-and-hold-after-costs baseline
# ---------------------------------------------------------------------------


def buy_and_hold(bars: Sequence[Bar], wf: WalkForwardConfig):
    """Buy at the first bar's open, sell at the last bar's close, paying
    taker fee and slippage on both sides. Returns (trades, equity_curve,
    metrics) matching the engine's shapes."""
    fee = wf.taker_fee_bps / 1e4
    slip = wf.slippage_bps / 1e4
    entry = bars[0].open * (1.0 + slip)
    qty = wf.initial_equity / entry
    entry_fee = wf.initial_equity * fee
    exit_fill = bars[-1].close * (1.0 - slip)
    exit_fee = qty * exit_fill * fee
    pnl = qty * (exit_fill - entry)
    equity_curve = [(b.open_time_ms, qty * b.close - entry_fee) for b in bars]
    # The last point is the equity after the sale (exit slippage and fee),
    # like the engine's closed-out strategy curves.
    equity_curve[-1] = (bars[-1].open_time_ms, wf.initial_equity + pnl - entry_fee - exit_fee)
    trade = Trade(
        entry_time_ms=bars[0].open_time_ms,
        exit_time_ms=bars[-1].open_time_ms,
        side="long",
        entry_price=entry,
        exit_price=exit_fill,
        qty=qty,
        pnl=pnl,
        fees=entry_fee + exit_fee,
        funding_paid=0.0,
        reason="end_of_data",
    )
    interval = median_interval_ms(bars)
    metrics = compute_metrics(equity_curve, [trade], interval, wf.initial_equity)
    return [trade], equity_curve, metrics


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _window_metrics(
    bars: Sequence[Bar], windows, variant: Variant, funding, bar_ms: int | None = None
) -> list[dict]:
    rows = []
    for _, _, ts, te in windows:
        result = run_backtest(bars[ts:te], variant.cfg, funding)
        rows.append(_result_row(result, variant.cfg.initial_equity, bar_ms, variant.cfg.slippage_bps))
    return rows


def _result_row(result, initial_equity: float, bar_ms: int | None = None, slippage_bps: float = 0.0) -> dict:
    return {
        "initial_equity": initial_equity,
        "slippage_bps": slippage_bps,
        "metrics": result.metrics,
        "trades": result.trades,
        "daily": daily_returns(result.equity_curve, start_equity=initial_equity, bar_ms=bar_ms),
    }


def _bootstrap(rows: list[dict], wf: WalkForwardConfig, gate: RiskGateConfig):
    # Non-overlapping windows only, like significance and VaR.
    return trade_bootstrap(
        trade_returns(rows[:: independent_stride(wf)], wf.initial_equity),
        dd_limit_pct=gate.max_drawdown_pct,
        ruin_floor_pct=RUIN_FLOOR_PCT,
    )


def window_returns(rows: list[dict]) -> list[float]:
    """Per-window OOS returns as fractions (0.01 = 1%)."""
    return [r["metrics"]["total_return_pct"] / 100.0 for r in rows]


def independent_stride(cfg: WalkForwardConfig) -> int:
    """Window stride that leaves OOS test slices non-overlapping."""
    if cfg.step_bars >= cfg.test_bars:
        return 1
    return math.ceil(cfg.test_bars / cfg.step_bars)


def trade_returns(rows: list[dict], initial_equity: float) -> list[float]:
    """Net closed-trade results (after fees and funding) as fractions of the
    window's starting equity, in time order (Monte Carlo input, CR-11-07)."""
    out = []
    for r in rows:
        # Each window starts fresh with the variant's own starting equity.
        equity = r.get("initial_equity", initial_equity)
        for t in r["trades"]:
            net = t.pnl - t.fees - t.funding_paid
            # Positions are sized on the equity before entry, so that is
            # the denominator (100 -> +100 -> -100 is +100% then -50%).
            out.append(net / equity if equity > 0.0 else -1.0)
            equity += net
            if equity <= 0.0:
                break
    return out


def independent_returns(rows: list[dict], stride: int) -> list[float]:
    """Window returns of non-overlapping windows only (significance samples)."""
    return window_returns(rows[::stride])


def _significance(rows: list[dict], stride: int, windows_per_year: float) -> dict:
    """Significance of the non-overlapping windows, invalid if ANY window's
    return is non-finite (also those skipped by the stride)."""
    rets = independent_returns(rows, stride)
    if all(math.isfinite(r) for r in window_returns(rows)):
        return summarize(rets, windows_per_year)
    bad = summarize([math.nan], windows_per_year)
    bad["n"] = len(rets)
    return bad


def aggregate_window_rows(
    rows: list[dict], test_bars: int, bar_interval_ms: float, stride: int = 1
) -> dict:
    """Summarize per-window OOS results into one report row.

    ``stride`` > 1 means the windows overlap (step < test); significance then
    uses every ``stride``-th window so no bar is counted twice.
    """
    rets = [r["metrics"]["total_return_pct"] for r in rows]
    all_pnls = [t.pnl for r in rows for t in r["trades"]]
    windows_per_year = (MS_PER_YEAR / bar_interval_ms) / test_bars
    stitched = sharpe_ratio([r / 100.0 for r in rets], windows_per_year)
    n = len(rows)
    profitable = sum(1 for r in rets if r > 0)
    return {
        "num_windows": n,
        "median_window_return_pct": statistics.median(rets) if rets else 0.0,
        "worst_window_return_pct": min(rets) if rets else 0.0,
        "max_drawdown_pct": max(
            (r["metrics"]["max_drawdown_pct"] for r in rows), default=0.0
        ),
        "sharpe": stitched,
        "profit_factor": profit_factor(all_pnls),
        "pct_profitable_windows": (profitable / n * 100.0) if n else 0.0,
        # Daily VaR / CVaR over the non-overlapping windows (CR-12-01/02).
        "var_cvar": var_cvar([d for r in rows[::stride] for d in r.get("daily", [])]),
        # Non-overlapping window returns are the samples: with few windows,
        # p-values and intervals are wide by design (CR-10-03 / CR-10-04).
        "significance_window_stride": stride,
        "significance": _significance(rows, stride, windows_per_year),
    }


def select_variant(
    train_bars: Sequence[Bar], grid: Sequence[Variant], funding
) -> Variant:
    """Pick the best variant on the TRAIN SLICE ONLY.

    By Sharpe, tie-break by lower max drawdown, then grid order. The test
    slice is never passed to this function — train/test separation holds
    by construction.
    """
    best = None
    best_key = None
    for variant in grid:
        result = run_backtest(list(train_bars), variant.cfg, funding)
        key = (-result.metrics["sharpe"], result.metrics["max_drawdown_pct"])
        if best_key is None or key < best_key:
            best_key = key
            best = variant
    return best


def _finite(x) -> bool:
    return isinstance(x, int | float) and math.isfinite(x)


def _significance_reasons(report_row: dict, gate: RiskGateConfig) -> list[str]:
    """Fail closed: unusable statistics, too few windows or a non-positive
    mean never pass a significance gate."""
    sig = report_row.get("significance") or {}
    if not sig.get("valid", False):
        return ["significance unavailable (non-finite returns)"]
    reasons = []
    if not sig.get("mean", 0.0) > 0.0:
        reasons.append("mean window return is not positive")
    n_eff = sig.get("effective_n")
    n_eff = sig.get("n", 0) if n_eff is None else n_eff
    if n_eff < MIN_GATE_SAMPLES:
        reasons.append(
            f"too few independent windows for a significance gate: effective {n_eff:.1f} < {MIN_GATE_SAMPLES}"
        )
    if gate.max_p_value is not None:
        p = sig.get("p_value")
        if not _finite(p):
            reasons.append("significance unavailable (no p-value)")
        else:
            if p > gate.max_p_value:
                reasons.append(f"mean window return not significant: p {p:.3f} > {gate.max_p_value:.3f}")
    if gate.min_deflated_sharpe_prob is not None:
        prob = (report_row.get("deflated_sharpe") or {}).get("probability")
        if not _finite(prob):
            reasons.append("significance unavailable (no deflated Sharpe)")
        elif prob < gate.min_deflated_sharpe_prob:
            reasons.append(f"deflated Sharpe probability {prob:.3f} below {gate.min_deflated_sharpe_prob:.3f}")
    return reasons


def evaluate_gate(report_row: dict, baseline_row: dict, gate: RiskGateConfig) -> dict:
    """Return {"verdict": "PASS"|"FAIL", "reasons": [...]}."""
    reasons = []
    if gate.must_beat_spot and not (
        report_row["median_window_return_pct"]
        > baseline_row["median_window_return_pct"]
    ):
        reasons.append(
            f"median OOS return {report_row['median_window_return_pct']:.2f}%"
            " does not beat spot baseline "
            f"{baseline_row['median_window_return_pct']:.2f}%"
        )
    if report_row["max_drawdown_pct"] > gate.max_drawdown_pct:
        reasons.append(
            f"max drawdown {report_row['max_drawdown_pct']:.2f}% exceeds "
            f"limit {gate.max_drawdown_pct:.2f}%"
        )
    if report_row["sharpe"] < gate.min_sharpe:
        reasons.append(
            f"sharpe {report_row['sharpe']:.3f} below minimum {gate.min_sharpe:.3f}"
        )
    if report_row["pct_profitable_windows"] < gate.min_profitable_windows_pct:
        reasons.append(
            f"profitable windows {report_row['pct_profitable_windows']:.1f}%"
            f" below minimum {gate.min_profitable_windows_pct:.1f}%"
        )
    if gate.max_p_value is not None or gate.min_deflated_sharpe_prob is not None:
        reasons += _significance_reasons(report_row, gate)
    return {"verdict": "PASS" if not reasons else "FAIL", "reasons": reasons}


# ---------------------------------------------------------------------------
# Top-level runner
# ---------------------------------------------------------------------------


def run_walk_forward(
    bars: Sequence[Bar],
    wf: WalkForwardConfig,
    gate: RiskGateConfig,
    mode: str = "fixed",
    grid: Sequence[Variant] | None = None,
    funding=None,
) -> dict:
    if mode not in ("fixed", "select"):
        raise ValueError(f"bad mode: {mode}")
    if grid is None:
        grid = default_grid(wf)
    windows = make_windows(len(bars), wf)
    if not windows:
        raise ValueError(
            f"not enough bars ({len(bars)}) for train={wf.train_bars} "
            f"+ test={wf.test_bars}"
        )
    interval = median_interval_ms(bars)

    # Spot buy-and-hold-after-costs baseline over the same OOS windows.
    baseline_rows = []
    for _, _, ts, te in windows:
        trades, curve, metrics = buy_and_hold(bars[ts:te], wf)
        baseline_rows.append(
            {
                "metrics": metrics,
                "trades": trades,
                "initial_equity": wf.initial_equity,
                "daily": daily_returns(curve, start_equity=wf.initial_equity, bar_ms=round(interval)),
            }
        )
    stride = independent_stride(wf)
    # Regime labels (CR-01-10): causal per-bar trend/crash label over a
    # 30-day lookback; each OOS window takes its most common label.
    regime_cfg = RegimeConfig(lookback_bars=max(1, round(30 * 86_400_000 / interval)))
    bar_labels = label_bars(bars, regime_cfg)
    window_labels = [window_regime(bar_labels[ts:te]) for _, _, ts, te in windows]

    def by_regime(rows):
        rets = [r["metrics"]["total_return_pct"] for r in rows[::stride]]
        return regime_breakdown(rets, window_labels[::stride])

    def attribution(rows, slippage_bps):
        # Non-overlapping windows only, like the other statistics. Each
        # window is costed with the slippage its own backtest used (select
        # mode can mix variants).
        picked = rows[::stride]
        out = attribute([t for r in picked for t in r["trades"]], slippage_bps, wf.initial_equity)
        if any(r.get("slippage_bps", slippage_bps) != slippage_bps for r in picked):
            parts = [attribute(r["trades"], r.get("slippage_bps", slippage_bps), wf.initial_equity) for r in picked]
            for key in ("gross", "slippage"):
                out["totals"][key] = sum(p["totals"][key] for p in parts)
        return out

    baseline = aggregate_window_rows(baseline_rows, wf.test_bars, interval, stride)
    baseline["by_regime"] = by_regime(baseline_rows)
    baseline["attribution"] = attribution(baseline_rows, wf.slippage_bps)
    # Stress scenarios (CR-12-04) run on the most recent OOS test slice.
    last_test = bars[windows[-1][2] : windows[-1][3]]
    baseline["name"] = "spot-buy-and-hold-after-costs"

    variants_out = []
    if mode == "fixed":
        # Fixed mode compares every grid variant OOS, so the deflated Sharpe
        # (CR-10-09) corrects for all of them.
        # Summarize each variant at once and keep only its row and returns
        # (not every trade of every variant). Variants with an identical OOS
        # return series (e.g. spot long_only vs long_short: spot cannot
        # short) count as one trial.
        pending = []
        distinct = {}
        excluded = 0
        for variant in grid:
            rows = _window_metrics(bars, windows, variant, funding, round(interval))
            row = aggregate_window_rows(rows, wf.test_bars, interval, stride)
            row["name"] = variant.name
            row["by_regime"] = by_regime(rows)
            row["attribution"] = attribution(rows, variant.cfg.slippage_bps)
            row["monte_carlo"] = _bootstrap(rows, wf, gate)
            row["stress"] = stress_test(last_test, variant.cfg, funding)
            rets = independent_returns(rows, stride)
            # Same validity as the significance row (all windows finite,
            # including those the non-overlap stride skips).
            if row["significance"].get("valid", True):
                distinct.setdefault(tuple(round(r, 12) for r in rets), per_period_sharpe(rets))
            else:
                excluded += 1  # unusable data: not a trial, reported instead
            pending.append((row, rets))
        trial_sharpes = list(distinct.values())
        num_trials = len(trial_sharpes)
        for row, rets in pending:
            row["deflated_sharpe"] = (
                deflated_sharpe(rets, trial_sharpes, effective_n=row["significance"].get("effective_n"))
                if row["significance"].get("valid", True)
                else None  # unusable returns: no DSR, the gate fails closed
            )
            row["gate"] = evaluate_gate(row, baseline, gate)
            variants_out.append(row)
    else:  # select
        rows = []
        selections = []
        for trs, tre, ts, te in windows:
            chosen = select_variant(bars[trs:tre], grid, funding)
            selections.append(chosen.name)
            result = run_backtest(bars[ts:te], chosen.cfg, funding)
            rows.append(_result_row(result, chosen.cfg.initial_equity, round(interval), chosen.cfg.slippage_bps))
        row = aggregate_window_rows(rows, wf.test_bars, interval, stride)
        row["name"] = "select-best-on-train"
        row["selections"] = selections
        row["by_regime"] = by_regime(rows)
        row["attribution"] = attribution(rows, wf.slippage_bps)
        # By strategy: net P&L of each variant over the windows it was chosen.
        by_choice: dict[str, dict] = {}
        for name, r in zip(selections[::stride], rows[::stride], strict=True):
            a = attribute(r["trades"], r.get("slippage_bps", wf.slippage_bps), wf.initial_equity)["totals"]
            g = by_choice.setdefault(name, {"windows": 0, "trades": 0, "net": 0.0})
            g["windows"] += 1
            g["trades"] += a["trades"]
            g["net"] += a["net"]
        row["attribution"]["by_chosen_variant"] = by_choice
        row["monte_carlo"] = _bootstrap(rows, wf, gate)
        # Stress the rule as it stands at the end: the last window's choice.
        row["stress"] = stress_test(last_test, chosen.cfg, funding)
        # Select mode reports ONE rule (pick on train, freeze, test OOS); no
        # OOS result is compared across variants, so there is one trial and
        # the deflated Sharpe equals the probabilistic Sharpe vs 0.
        rets = independent_returns(rows, stride)
        num_trials = 1
        excluded = 0
        row["deflated_sharpe"] = (
            deflated_sharpe(rets, [per_period_sharpe(rets)], effective_n=row["significance"].get("effective_n"))
            if row["significance"].get("valid", True)
            else None
        )
        row["gate"] = evaluate_gate(row, baseline, gate)
        variants_out.append(row)

    return {
        "disclaimer": DISCLAIMER,
        "mode": mode,
        "config": {
            "train_bars": wf.train_bars,
            "test_bars": wf.test_bars,
            "step_bars": wf.step_bars,
            "initial_equity": wf.initial_equity,
            "taker_fee_bps": wf.taker_fee_bps,
            "slippage_bps": wf.slippage_bps,
            "funding_rate_bps_per_8h": wf.funding_rate_bps_per_8h,
            "maintenance_margin_rate": wf.maintenance_margin_rate,
        },
        "gate": {
            "max_drawdown_pct": gate.max_drawdown_pct,
            "min_sharpe": gate.min_sharpe,
            "min_profitable_windows_pct": gate.min_profitable_windows_pct,
            "must_beat_spot": gate.must_beat_spot,
            "max_p_value": gate.max_p_value,
            "min_deflated_sharpe_prob": gate.min_deflated_sharpe_prob,
        },
        "num_windows": len(windows),
        "num_trials": num_trials,
        "regime_config": {
            "lookback_bars": regime_cfg.lookback_bars,
            "trend_pct": regime_cfg.trend_pct,
            "crash_drawdown_pct": regime_cfg.crash_drawdown_pct,
        },
        "window_regimes": window_labels,
        "grid_size": len(grid),
        "excluded_trials": excluded,
        "baseline": baseline,
        "variants": variants_out,
    }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def _fmt_pct(x):
    return f"{x:.2f}%"


def _fmt_pf(x):
    return "inf" if math.isinf(x) else f"{x:.3f}"


def render_markdown(report: dict) -> str:
    lines = [
        "# Phase 4 Walk-Forward Validation Report",
        "",
        f"> {DISCLAIMER}",
        "",
        f"- Mode: `{report['mode']}`",
        (
            f"- Windows: {report['num_windows']} "
            f"(train={report['config']['train_bars']}, "
            f"test={report['config']['test_bars']}, "
            f"step={report['config']['step_bars']} bars)"
        ),
        (
            f"- Costs: taker {report['config']['taker_fee_bps']} bps, "
            f"slippage {report['config']['slippage_bps']} bps, "
            f"funding fallback {report['config']['funding_rate_bps_per_8h']} bps/8h"
        ),
        (
            f"- Risk gate: maxDD <= {report['gate']['max_drawdown_pct']}%, "
            f"sharpe >= {report['gate']['min_sharpe']}, "
            f"profitable windows >= {report['gate']['min_profitable_windows_pct']}%, "
            f"must beat spot: {report['gate']['must_beat_spot']}"
        ),
        "",
        "| Variant | Median OOS | Worst OOS | Max DD | Sharpe | PF | Win windows | Gate |",
        "|---|---|---|---|---|---|---|---|",
    ]
    b = report["baseline"]
    lines.append(
        f"| **{b['name']}** | {_fmt_pct(b['median_window_return_pct'])} "
        f"| {_fmt_pct(b['worst_window_return_pct'])} "
        f"| {_fmt_pct(b['max_drawdown_pct'])} | {b['sharpe']:.3f} "
        f"| {_fmt_pf(b['profit_factor'])} "
        f"| {_fmt_pct(b['pct_profitable_windows'])} | baseline |"
    )
    for v in report["variants"]:
        verdict = v["gate"]["verdict"]
        lines.append(
            f"| {v['name']} | {_fmt_pct(v['median_window_return_pct'])} "
            f"| {_fmt_pct(v['worst_window_return_pct'])} "
            f"| {_fmt_pct(v['max_drawdown_pct'])} | {v['sharpe']:.3f} "
            f"| {_fmt_pf(v['profit_factor'])} "
            f"| {_fmt_pct(v['pct_profitable_windows'])} | **{verdict}** |"
        )
    lines += [
        "",
        "## Significance (window returns as samples)",
        "",
        f"Deflated Sharpe corrects for {report['num_trials']} OOS-compared trial(s) "
        f"(grid of {report.get('grid_size', report['num_trials'])}). "
        f"Samples: every {report['baseline'].get('significance_window_stride', 1)}. window "
        "(non-overlapping). "
        f"Significance gate: max p {_gate_txt(report['gate'].get('max_p_value'))}, "
        f"min deflated Sharpe P {_gate_txt(report['gate'].get('min_deflated_sharpe_prob'))}. "
        "Few windows give wide intervals; treat a non-significant result as unproven, not as zero edge.",
        "",
        "p (t) and the Sharpe CI are corrected for lag-1 autocorrelation between windows; "
        "p (iid) and p (bootstrap) assume independent windows and overstate the evidence when it is positive.",
        "",
        "| Variant | t | p (t) | p (iid) | p (bootstrap) | Sharpe 95% CI | Win rate 95% CI | Deflated Sharpe P |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for v in [report["baseline"]] + report["variants"]:
        sig = v["significance"]
        if not sig.get("valid", True):
            lines.append(f"| {v['name']} | n/a (non-finite returns) | | | | | | |")
            continue
        ci = sig["sharpe_ci"]
        ci_txt = f"{ci['low']:.2f} .. {ci['high']:.2f}" if ci else "n/a"
        wr = sig["win_rate_ci"]
        dsr = v.get("deflated_sharpe")
        dsr_txt = _fmt_p(dsr["probability"]) if dsr else "-"
        lines.append(
            f"| {v['name']} | {sig['t_stat']:.2f} | {_fmt_p(sig['p_value'])} "
            f"| {_fmt_p(sig['p_value_iid'])} | {_fmt_p(sig['bootstrap_p_value'])} | {ci_txt} "
            f"| {wr[0] * 100:.0f}%..{wr[1] * 100:.0f}% | {dsr_txt} |"
        )
    lines += [
        "",
        "## Monte Carlo drawdown (trade-order bootstrap, 1000 paths)",
        "",
        "| Variant | Trades | Observed DD | DD p50 | DD p95 | DD p99 | P(DD > limit) | Final return p5..p95 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for v in report["variants"]:
        mc = v.get("monte_carlo")
        if not mc:
            lines.append(f"| {v['name']} | too few trades | | | | | | |")
            continue
        dd = mc["drawdown_pct"]
        fr = mc["final_return_pct"]
        lines.append(
            f"| {v['name']} | {mc['num_trades']} | {_fmt_pct(mc['observed_drawdown_pct'])} "
            f"| {_fmt_pct(dd['p50'])} | {_fmt_pct(dd['p95'])} | {_fmt_pct(dd['p99'])} "
            f"| {mc['prob_drawdown_over_limit'] * 100:.1f}% (limit {mc['dd_limit_pct']:g}%) "
            f"| {_fmt_pct(fr['p5'])}..{_fmt_pct(fr['p95'])} |"
        )
    lines += [
        "",
        f"Risk of ruin: share of paths whose equity falls below {100 - RUIN_FLOOR_PCT:g}% of the start.",
        "",
        "## Tail risk (daily returns over non-overlapping OOS windows)",
        "",
        "| Variant | Days | VaR 95% | CVaR 95% | VaR 99% | CVaR 99% | Worst day | P(ruin) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for v in [report["baseline"]] + report["variants"]:
        vc = v.get("var_cvar")
        mc = v.get("monte_carlo") or {}
        ruin = f"{mc['prob_ruin'] * 100:.1f}%" if "prob_ruin" in mc else "-"
        if not vc:
            lines.append(f"| {v['name']} | too few days | | | | | | {ruin} |")
            continue
        lines.append(
            f"| {v['name']} | {vc['n']} | {_fmt_pct(vc['var_95'] * 100)} | {_fmt_pct(vc['cvar_95'] * 100)} "
            f"| {_fmt_pct(vc['var_99'] * 100)} | {_fmt_pct(vc['cvar_99'] * 100)} "
            f"| {_fmt_pct(vc['worst_day'] * 100)} | {ruin} |"
        )
    lines += [
        "",
        "## Stress scenarios (last OOS window; shock at the bar nearest the middle where the strategy holds a position)",
        "",
        "| Variant | Base | Crash -20% | Crash -35% | Flash -30% 24h | Pump +30% | Liquidations |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in report["variants"]:
        st = v.get("stress")
        if not st:
            lines.append(f"| {v['name']} | window too short | | | | | |")
            continue
        if not st.get("in_position", True):
            lines.append(f"| {v['name']} | {_fmt_pct(st['base_return_pct'])} | no position in window | | | | |")
            continue
        by = {s["scenario"]: s for s in st["scenarios"]}
        cells = [
            (_fmt_pct(by[k]["return_pct"]) + (" (no recovery in window)" if by[k].get("recovery_observed") is False else ""))
            if k in by
            else "-"
            for k in ("crash_-20pct", "crash_-35pct", "flash_-30pct_24h", "pump_+30pct")
        ]
        liq = sum(s["liquidations"] for s in st["scenarios"])
        lines.append(f"| {v['name']} | {_fmt_pct(st['base_return_pct'])} | " + " | ".join(cells) + f" | {liq} |")
    lines += _regime_lines(report)
    lines += _attribution_lines(report)
    lines.append("")
    lines.append("## Gate failure reasons")
    lines.append("")
    any_reason = False
    for v in report["variants"]:
        if v["gate"]["verdict"] == "FAIL":
            any_reason = True
            lines.append(f"- `{v['name']}`: " + "; ".join(v["gate"]["reasons"]))
    if not any_reason:
        lines.append("- none — all variants passed the gate")
    if report["mode"] == "select":
        lines.append("")
        lines.append("## Selections per window (chosen on train slice only)")
        lines.append("")
        for i, name in enumerate(report["variants"][0].get("selections", [])):
            lines.append(f"- window {i}: `{name}`")
    lines += [
        "",
        "---",
        "",
        f"*{DISCLAIMER}*",
        "",
    ]
    return "\n".join(lines)


def _attribution_lines(report: dict) -> list[str]:
    """Expectancy and P&L attribution table (fixed mode: the five rows with
    the highest deflated Sharpe probability; every row is in the JSON)."""
    rows = report["variants"]
    if report["mode"] == "fixed":
        rows = sorted(rows, key=lambda v: -((v.get("deflated_sharpe") or {}).get("probability") or 0.0))[:5]
    rows = [v for v in [report["baseline"], *rows] if v.get("attribution")]
    if not rows:
        return []
    lines = [
        "",
        "## Expectancy and P&L attribution (closed trades, non-overlapping windows)",
        "",
        "1R = average net loss of the losing trades (the strategy has no stop-loss, so there is no initial "
        "risk to measure R against). Gross = before slippage, fees, funding and the liquidation cap; net = "
        "gross - slippage - fees - funding + liquidation cap. Amounts in the backtest's quote currency, "
        "summed over windows that each start with the initial equity.",
        "",
        "| Variant | Trades | Win rate | E / trade | E (R) | Gross | Slippage | Fees | Funding | Liq. cap | Net |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for v in rows:
        a = v["attribution"]
        t, e = a["totals"], a["expectancy"]
        wr = f"{e['win_rate'] * 100:.0f}%" if e["win_rate"] is not None else "-"
        exp = f"{e['expectancy']:.2f}" if e["expectancy"] is not None else "-"
        er = f"{e['expectancy_r']:+.2f}R" if e["expectancy_r"] is not None else "-"
        lines.append(
            f"| {v['name']} | {int(t['trades'])} | {wr} | {exp} | {er} | {t['gross']:.2f} | {t['slippage']:.2f} "
            f"| {t['fees']:.2f} | {t['funding']:.2f} | {t['liquidation_cap']:.2f} | {t['net']:.2f} |"
        )
    for v in rows:
        a = v["attribution"]
        if a.get("by_exit"):
            exits = ", ".join(f"{k} {g['net']:.2f} ({int(g['trades'])})" for k, g in sorted(a["by_exit"].items()))
            sides = ", ".join(f"{k} {g['net']:.2f} ({int(g['trades'])})" for k, g in sorted(a["by_side"].items()))
            lines.append(f"- `{v['name']}` net by side: {sides}; by exit: {exits}")
        choice = a.get("by_chosen_variant")
        if choice:
            top = sorted(choice.items(), key=lambda kv: kv[1]["net"])
            lines.append(
                f"- `{v['name']}` net by chosen variant: "
                + ", ".join(f"{k} {g['net']:.2f} ({g['windows']} windows)" for k, g in top)
            )
    return lines


def _regime_lines(report: dict) -> list[str]:
    """Per-regime table: baseline plus the reported rows (fixed mode: the five
    with the highest deflated Sharpe probability; all rows are in the JSON)."""
    rc = report.get("regime_config")
    if not rc:
        return []
    stride = report["baseline"].get("significance_window_stride", 1)
    counts = Counter(report["window_regimes"][::stride])
    order = [r for r in ("bull", "range", "bear", "crash", "unlabelled") if r in counts]
    rows = report["variants"]
    if report["mode"] == "fixed":
        rows = sorted(rows, key=lambda v: -((v.get("deflated_sharpe") or {}).get("probability") or 0.0))[:5]
    lines = [
        "",
        "## Returns by market regime (per OOS window)",
        "",
        f"Causal label per bar over {rc['lookback_bars']} bars: crash = {rc['crash_drawdown_pct']:g}% below the "
        f"lookback high; bull / bear = lookback return >= +{rc['trend_pct']:g}% / <= -{rc['trend_pct']:g}%; "
        "else range. A window takes its most common label. Windows: "
        + ", ".join(f"{r} {counts[r]}" for r in order)
        + ".",
        "",
        "| Variant | " + " | ".join(f"{r}: mean / worst / win%" for r in order) + " |",
        "|---|" + "---|" * len(order),
    ]
    for v in [report["baseline"], *rows]:
        br = v.get("by_regime") or {}
        cells = []
        for r in order:
            g = br.get(r)
            cells.append(
                f"{g['mean_return_pct']:.2f}% / {g['worst_return_pct']:.2f}% / {g['pct_profitable']:.0f}%" if g else "-"
            )
        lines.append(f"| {v['name']} | " + " | ".join(cells) + " |")
    return lines


def _gate_txt(x):
    return "off" if x is None else f"{x:g}"


def _fmt_p(x):
    return "n/a" if x is None or not math.isfinite(x) else f"{x:.3f}"


def _strict_json(obj):
    """Replace non-finite floats so the JSON report is strict JSON.

    +/-inf become the strings "Infinity" / "-Infinity"; NaN becomes null.
    """
    if isinstance(obj, float) and not math.isfinite(obj):
        if math.isnan(obj):
            return None
        return "Infinity" if obj > 0 else "-Infinity"
    if isinstance(obj, dict):
        return {k: _strict_json(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_strict_json(v) for v in obj]
    return obj


def _jsonable(obj):
    if isinstance(obj, float) and not math.isfinite(obj):
        return "Infinity" if obj > 0 else "-Infinity"
    raise TypeError(type(obj).__name__)


def write_reports(report: dict, md_path=None, json_path=None) -> None:
    if md_path:
        Path(md_path).parent.mkdir(parents=True, exist_ok=True)
        Path(md_path).write_text(render_markdown(report))
    if json_path:
        Path(json_path).parent.mkdir(parents=True, exist_ok=True)
        Path(json_path).write_text(
            json.dumps(_strict_json(report), indent=2, default=_jsonable, allow_nan=False)
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_ema_pairs(text: str):
    return [tuple(int(x) for x in p.split("/")) for p in text.split(",")]


def _parse_floats(text: str):
    return [float(x) for x in text.split(",")]


def _parse_instruments(text: str):
    out = []
    for tok in text.split(","):
        name, _, lev = tok.partition(":")
        out.append((name, int(lev) if lev else 1))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Phase 4 walk-forward validator. " + DISCLAIMER
    )
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", help="bar cache CSV")
    source.add_argument(
        "--lake-symbol",
        help="read closed bars from the Data Lakehouse Silver layer (e.g. BTCUSDT)",
    )
    ap.add_argument("--lake-interval", default="1h")
    ap.add_argument("--lake-venue", default="binance_futures")
    ap.add_argument("--data-lake-uri", default=None)
    ap.add_argument(
        "--funding-csv", default=None, help="optional funding series CSV (time_ms,rate)"
    )
    ap.add_argument("--out", help="markdown report path")
    ap.add_argument("--json", dest="json_out", help="JSON report path")
    ap.add_argument("--mode", choices=["fixed", "select"], default="fixed")
    ap.add_argument("--train", type=int, default=2160)
    ap.add_argument("--test", type=int, default=720)
    ap.add_argument("--step", type=int, default=720)
    ap.add_argument(
        "--ema-pairs",
        default=None,
        help="e.g. '9/21,12/26,20/50' (default grid if unset)",
    )
    ap.add_argument("--adx-thresholds", default=None, help="e.g. '20,25,30'")
    ap.add_argument("--modes", default=None, help="e.g. 'long_only,long_short'")
    ap.add_argument(
        "--instruments",
        default=None,
        help="e.g. 'spot:1,futures:1,futures:2,futures:3,futures:5'",
    )
    ap.add_argument("--taker-fee-bps", type=float, default=5.0)
    ap.add_argument("--slippage-bps", type=float, default=2.0)
    ap.add_argument("--funding-bps-per-8h", type=float, default=1.0)
    ap.add_argument("--initial-equity", type=float, default=10000.0)
    ap.add_argument("--gate-max-dd", type=float, default=25.0)
    ap.add_argument("--gate-min-sharpe", type=float, default=0.0)
    ap.add_argument("--gate-min-profitable-pct", type=float, default=40.0)
    ap.add_argument(
        "--gate-must-beat-spot", action=argparse.BooleanOptionalAction, default=True
    )
    ap.add_argument(
        "--gate-max-p-value",
        type=float,
        default=None,
        help="fail variants whose mean window return has p above this (off by default)",
    )
    ap.add_argument(
        "--gate-min-dsr",
        type=float,
        default=None,
        help="fail variants whose deflated Sharpe probability is below this (off by default)",
    )
    args = ap.parse_args(argv)
    for flag, value in (("--gate-max-p-value", args.gate_max_p_value), ("--gate-min-dsr", args.gate_min_dsr)):
        if value is not None and not (math.isfinite(value) and 0.0 <= value <= 1.0):
            ap.error(f"{flag} must be a probability between 0 and 1, got {value}")

    from data import load_csv, load_funding_csv

    if args.lake_symbol:
        import lake_source

        lake_uri = args.data_lake_uri or lake_source.DEFAULT_LAKE_URI
        bars, quality = lake_source.load_bars(
            args.lake_symbol,
            interval=args.lake_interval,
            venue=args.lake_venue,
            data_lake_uri=lake_uri,
        )
        if quality.gaps:
            print(
                f"WARNING: {quality.missing_bars} missing bars in {len(quality.gaps)} gaps",
                file=sys.stderr,
            )
        funding = (
            load_funding_csv(args.funding_csv)
            if args.funding_csv
            else lake_source.load_funding(
                args.lake_symbol, venue=args.lake_venue, data_lake_uri=lake_uri
            )
            or None
        )
    else:
        bars = load_csv(args.csv)
        funding = load_funding_csv(args.funding_csv) if args.funding_csv else None
    wf = WalkForwardConfig(
        train_bars=args.train,
        test_bars=args.test,
        step_bars=args.step,
        initial_equity=args.initial_equity,
        taker_fee_bps=args.taker_fee_bps,
        slippage_bps=args.slippage_bps,
        funding_rate_bps_per_8h=args.funding_bps_per_8h,
    )
    gate = RiskGateConfig(
        max_drawdown_pct=args.gate_max_dd,
        min_sharpe=args.gate_min_sharpe,
        min_profitable_windows_pct=args.gate_min_profitable_pct,
        must_beat_spot=args.gate_must_beat_spot,
        max_p_value=args.gate_max_p_value,
        min_deflated_sharpe_prob=args.gate_min_dsr,
    )
    grid = None
    if any([args.ema_pairs, args.adx_thresholds, args.modes, args.instruments]):
        grid = build_grid(
            wf,
            ema_pairs=_parse_ema_pairs(args.ema_pairs)
            if args.ema_pairs
            else [(9, 21), (12, 26), (20, 50)],
            adx_thresholds=_parse_floats(args.adx_thresholds)
            if args.adx_thresholds
            else [20.0, 25.0, 30.0],
            modes=args.modes.split(",") if args.modes else ["long_only", "long_short"],
            instruments=_parse_instruments(args.instruments)
            if args.instruments
            else [
                ("spot", 1),
                ("futures", 1),
                ("futures", 2),
                ("futures", 3),
                ("futures", 5),
            ],
        )
    report = run_walk_forward(
        bars, wf, gate, mode=args.mode, grid=grid, funding=funding
    )
    write_reports(report, md_path=args.out, json_path=args.json_out)
    print(render_markdown(report))
    return 0  # always 0: this is research tooling, gate lives in the report


if __name__ == "__main__":
    raise SystemExit(main())
