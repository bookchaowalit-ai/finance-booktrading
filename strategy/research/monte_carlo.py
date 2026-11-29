#!/usr/bin/env python3
"""Monte Carlo trade-order bootstrap of drawdown (read-only research).

Spec (factor registry CR-11-07): resample the strategy's closed-trade
returns with replacement, compound each path from 1.0, and report the
distribution of the maximum drawdown (as a positive magnitude) and of the
final return. A single backtest shows one ordering of trades; the bootstrap
shows how bad the drawdown could have been with the same trades in another
order or mix. ``prob_drawdown_over_limit`` is the share of paths whose
drawdown exceeds the risk budget.

Trade returns are fractions of equity (0.01 = +1%). A loss of 100% or more
ends the path at zero (ruin). Seeded, so a report is reproducible. Python
standard library only. Places no orders, uses no credentials, gives no
investment advice.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

MIN_TRADES = 2


def max_drawdown_pct(equity: Sequence[float]) -> float:
    """Largest peak-to-trough fall of an equity path, in percent (>= 0)."""
    peak = -math.inf
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0.0:
            worst = max(worst, (peak - value) / peak * 100.0)
    return worst


def _path_stats(trade_returns: Sequence[float]) -> tuple[float, float, float]:
    """(max drawdown %, final return %, lowest equity as a fraction of start)."""
    equity = 1.0
    peak = 1.0
    worst = 0.0
    low = 1.0
    for r in trade_returns:
        equity = max(0.0, equity * (1.0 + r))
        peak = max(peak, equity)
        low = min(low, equity)
        worst = max(worst, (peak - equity) / peak * 100.0)
        if equity == 0.0:
            break
    return worst, (equity - 1.0) * 100.0, low


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile of an ascending list (q in 0..100)."""
    if not sorted_values:
        return 0.0
    pos = (len(sorted_values) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def trade_bootstrap(
    trade_returns: Sequence[float],
    n_sims: int = 1000,
    seed: int = 0,
    dd_limit_pct: float = 25.0,
    ruin_floor_pct: float = 50.0,
) -> dict | None:
    """Bootstrap the drawdown distribution. None below 2 trades or on bad input.

    ``prob_ruin`` (CR-12-09) is the share of paths whose equity ever falls
    below ``1 - ruin_floor_pct / 100`` of the start (default: half lost).
    """
    n = len(trade_returns)
    if n < MIN_TRADES or n_sims < 1 or not all(math.isfinite(r) for r in trade_returns):
        return None
    rng = random.Random(seed)
    floor = 1.0 - ruin_floor_pct / 100.0
    dds = []
    finals = []
    ruined = 0
    for _ in range(n_sims):
        path = [rng.choice(trade_returns) for _ in range(n)]
        dd, final, low = _path_stats(path)
        dds.append(dd)
        finals.append(final)
        if low < floor:
            ruined += 1
    observed_dd, observed_final, _ = _path_stats(trade_returns)
    dds.sort()
    finals.sort()
    return {
        "num_trades": n,
        "n_sims": n_sims,
        "seed": seed,
        "dd_limit_pct": dd_limit_pct,
        "observed_drawdown_pct": observed_dd,
        "observed_return_pct": observed_final,
        "drawdown_pct": {
            "p50": _percentile(dds, 50),
            "p95": _percentile(dds, 95),
            "p99": _percentile(dds, 99),
        },
        "final_return_pct": {
            "p5": _percentile(finals, 5),
            "p50": _percentile(finals, 50),
            "p95": _percentile(finals, 95),
        },
        "prob_drawdown_over_limit": sum(1 for d in dds if d > dd_limit_pct) / n_sims,
        "ruin_floor_pct": ruin_floor_pct,
        "prob_ruin": ruined / n_sims,
    }
