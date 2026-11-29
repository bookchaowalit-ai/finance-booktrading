#!/usr/bin/env python3
"""Tail-risk metrics and stress scenarios (read-only research).

Spec (factor registry CR-12-01, CR-12-02, CR-12-04, CR-12-09):

* CR-12-01 VaR: historical value at risk of daily strategy returns at 95%
  and 99%, reported as a positive loss fraction (0.05 = a 5% daily loss).
  The lower quantile is linearly interpolated.
* CR-12-02 CVaR: expected shortfall, the mean loss of the days at or
  beyond the VaR quantile; never below VaR.
* CR-12-04 Tail risk / stress: re-run the strategy on the same bars with a
  shock injected at one bar: permanent crashes (-20%, -35%), a flash crash
  (-30% for 24 bars, then back) and a pump (+30%, hurts shorts). The shock
  happens inside the bar (open unchanged, the low or high reaches the
  shocked level), so stops and liquidations see it.
* CR-12-09 Risk of ruin lives in ``monte_carlo.trade_bootstrap``
  (``ruin_floor_pct``): share of bootstrap paths whose equity ever falls
  below the floor.

Daily returns come from the last equity value of each UTC day. Python
standard library only. Places no orders, uses no credentials, gives no
investment advice.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from futures_backtest import Bar, StrategyConfig, max_drawdown_pct, run_backtest

DAY_MS = 86_400_000
MIN_VAR_SAMPLES = 20
MIN_STRESS_BARS = 10


# ---------------------------------------------------------------------------
# VaR / CVaR
# ---------------------------------------------------------------------------


def daily_returns(equity_curve: Sequence, start_equity: float | None = None, bar_ms: int | None = None) -> list[float]:
    """Close-to-close returns of full UTC days from ``[(open_time_ms, equity), ...]``.

    Each point is the equity at the close of the bar opening at that time.
    A day counts only when its bars cover it from 00:00 to 24:00 UTC and
    the equity at the end of the previous day is known (the previous full
    day's close, or ``start_equity`` when the first bar opens at 00:00).
    Partial days at a window's edges and returns across missing days are
    not daily samples. ``bar_ms`` defaults to the smallest bar spacing.
    """
    # Stable sort by time only: the engine appends a final point with the
    # same timestamp after closing out, and that later point must win.
    points = sorted(((int(t), float(eq)) for t, eq in equity_curve), key=lambda p: p[0])
    if not points:
        return []
    if bar_ms is None:
        gaps = [b[0] - a[0] for a, b in pairwise(points) if b[0] > a[0]]
        if not gaps:
            return []
        bar_ms = min(gaps)
    days: dict[int, list[tuple[int, float]]] = {}
    for t, eq in points:
        days.setdefault(t // DAY_MS, []).append((t, eq))

    if bar_ms > DAY_MS:
        return []  # bars longer than a day cannot give daily returns
    per_day = DAY_MS // bar_ms

    def full(d: int) -> bool:
        """Every bar of the UTC day is present, back to back, 00:00 to 24:00."""
        pts = days.get(d)
        if not pts or DAY_MS % bar_ms or pts[0][0] != d * DAY_MS:
            return False
        opens = sorted({t for t, _ in pts})
        return len(opens) == per_day and all(b - a == bar_ms for a, b in pairwise(opens))

    def ends_at_midnight(d: int) -> bool:
        pts = days.get(d)
        return bool(pts) and pts[-1][0] + bar_ms == (d + 1) * DAY_MS

    out = []
    first_day = min(days)
    for d in sorted(days):
        if not full(d):
            continue
        if ends_at_midnight(d - 1):
            ref = days[d - 1][-1][1]  # equity at 00:00, partial day or not
        elif d == first_day and start_equity is not None:
            ref = float(start_equity)
        else:
            continue
        if ref <= 0.0:
            break  # ruined: no further returns
        out.append(days[d][-1][1] / ref - 1.0)
    return out


def _lower_quantile(sorted_values: Sequence[float], q: float) -> float:
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def historical_var(returns: Sequence[float], level: float = 0.95) -> float:
    """Historical VaR as a positive loss fraction; 0 when the quantile is a gain."""
    q = _lower_quantile(sorted(returns), 1.0 - level)
    return max(0.0, -q)


def _cvar(sorted_returns: Sequence[float], level: float) -> float:
    """Mean of the worst (1 - level) fraction of days; a partial last day
    is weighted, so ties at the cutoff cannot dilute the tail."""
    tail = (1.0 - level) * len(sorted_returns)
    if tail <= 0.0:
        return 0.0
    whole = math.floor(tail)
    total = sum(sorted_returns[:whole])
    frac = tail - whole
    if frac > 0.0 and whole < len(sorted_returns):
        total += frac * sorted_returns[whole]
    return max(0.0, -total / tail)


def var_cvar(returns: Sequence[float]) -> dict | None:
    """95/99% VaR and CVaR of daily returns. None below 20 days or on bad input."""
    if len(returns) < MIN_VAR_SAMPLES or not all(math.isfinite(r) for r in returns):
        return None
    s = sorted(returns)
    return {
        "n": len(s),
        "var_95": historical_var(s, 0.95),
        "var_99": historical_var(s, 0.99),
        "cvar_95": _cvar(s, 0.95),
        "cvar_99": _cvar(s, 0.99),
        "worst_day": max(0.0, -s[0]),
    }


# ---------------------------------------------------------------------------
# Stress scenarios
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    name: str
    pct: float  # price move, -0.2 = -20%
    recover_after_ms: int | None = None  # time until prices return; None = permanent


DEFAULT_SCENARIOS = (
    Scenario("crash_-20pct", -0.20),
    Scenario("crash_-35pct", -0.35),
    Scenario("flash_-30pct_24h", -0.30, recover_after_ms=24 * 3_600_000),
    Scenario("pump_+30pct", 0.30),
)


def apply_shock(bars: Sequence[Bar], at: int, pct: float, recover_after_ms: int | None = None) -> list[Bar]:
    """Return a copy of ``bars`` with a price shock starting inside bar ``at``.

    The shock bar closes at the shocked level. The backtest engine checks
    liquidation on the bar close, so these scenarios (which close at the
    shocked price) are seen; an intrabar wick that recovers before the
    close is not modelled.
    """
    if not 0 <= at < len(bars):
        raise ValueError(f"shock index {at} outside 0..{len(bars) - 1}")
    m = 1.0 + pct
    if recover_after_ms is None:
        end = len(bars)
    else:
        until = bars[at].open_time_ms + recover_after_ms
        end = next((i for i in range(at, len(bars)) if bars[i].open_time_ms >= until), len(bars))
    out = list(bars[:at])
    b = bars[at]
    if pct < 0:
        shock_bar = Bar(b.open_time_ms, b.open, b.high, min(b.low, b.low * m), b.close * m, b.volume)
    else:
        shock_bar = Bar(b.open_time_ms, b.open, max(b.high, b.high * m), b.low, b.close * m, b.volume)
    out.append(shock_bar)
    for x in bars[at + 1 : end]:
        out.append(Bar(x.open_time_ms, x.open * m, x.high * m, x.low * m, x.close * m, x.volume))
    out.extend(bars[end:])
    return out


def stress_test(
    bars: Sequence[Bar],
    cfg: StrategyConfig,
    funding,
    scenarios: Sequence[Scenario] = DEFAULT_SCENARIOS,
    at_fraction: float = 0.5,
) -> dict | None:
    """Strategy P&L under each shock vs the unshocked run on the same bars.

    The shock lands on the bar nearest ``at_fraction`` of the window where
    the unshocked run holds a position (a shock while flat only rescales
    prices and tests nothing). With no position in the window the result
    is ``{"in_position": False, ...}`` and no scenario is run.
    """
    if len(bars) < MIN_STRESS_BARS:
        return None
    base = run_backtest(list(bars), cfg, funding)
    target = min(len(bars) - 1, max(1, int(len(bars) * at_fraction)))

    # end_of_data and liquidated exits happen at the bar close, so that bar
    # is still held; signal exits fill at the bar open, so it is not.
    def _holds(t, ms):
        if t.reason in ("end_of_data", "liquidated"):
            return t.entry_time_ms <= ms <= t.exit_time_ms
        return t.entry_time_ms <= ms < t.exit_time_ms

    held = [i for i, b in enumerate(bars) if i >= 1 and any(_holds(t, b.open_time_ms) for t in base.trades)]
    if not held:
        return {
            "in_position": False,
            "shock_bar": None,
            "base_return_pct": base.metrics["total_return_pct"],
            "base_max_drawdown_pct": max_drawdown_pct(base.equity_curve),
            "scenarios": [],
            "worst_return_pct": None,
        }
    at = min(held, key=lambda i: (abs(i - target), i))
    out = []
    for sc in scenarios:
        res = run_backtest(apply_shock(bars, at, sc.pct, sc.recover_after_ms), cfg, funding)
        # A recovering shock that the window ends before is a permanent one in
        # effect: flag it instead of reporting it as a tested recovery.
        recovery_seen = (
            None
            if sc.recover_after_ms is None
            else bars[-1].open_time_ms >= bars[at].open_time_ms + sc.recover_after_ms
        )
        out.append(
            {
                "recovery_observed": recovery_seen,
                "scenario": sc.name,
                "return_pct": res.metrics["total_return_pct"],
                "max_drawdown_pct": max_drawdown_pct(res.equity_curve),
                "liquidations": res.metrics.get("num_liquidations", 0),
            }
        )
    return {
        "in_position": True,
        "shock_bar": at,
        "base_return_pct": base.metrics["total_return_pct"],
        "base_max_drawdown_pct": max_drawdown_pct(base.equity_curve),
        "scenarios": out,
        "worst_return_pct": min(s["return_pct"] for s in out),
    }
