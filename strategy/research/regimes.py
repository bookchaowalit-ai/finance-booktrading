#!/usr/bin/env python3
"""Market regime labels and per-regime metrics (read-only research).

Spec (factor registry CR-01-10):

* Trend/crash label per bar, causal (uses bars up to and including that
  bar only). Over the last ``lookback_bars``:
  - ``crash``: close is at least ``crash_drawdown_pct`` below the highest
    close of the lookback (overrides the trend labels);
  - ``bull``: lookback return >= ``trend_pct``;
  - ``bear``: lookback return <= -``trend_pct``;
  - ``range``: otherwise. Bars inside the first lookback are unlabelled.
* A walk-forward window takes the most common label of its test bars; ties
  go to the more severe label (crash > bear > bull > range).
* ``regime_breakdown`` groups per-window returns by window regime.
* ``atr_percentile_regime`` mirrors the volatility regime of the live
  ``RealGridBot._detect_regime`` (ATR percentile of the latest bar among
  the rolling ATRs of the last 100 bars), so research and the bot speak the
  same volatility labels. It does not replace or change the bot's own code.
  Known bot defect, mirrored on purpose: the bot's docstring says high_vol
  is 75-90, but ``REGIME_THRESHOLDS["high_vol"]`` is 90, the same as
  ``extreme``, so the bot never returns high_vol. ``high_vol_pct`` defaults
  to 90 to match what the bot does; pass 75 for the documented intent.

Python standard library only. Places no orders, uses no credentials, gives
no investment advice.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from futures_backtest import Bar

REGIMES = ("bull", "bear", "range", "crash")
SEVERITY = {"crash": 3, "bear": 2, "bull": 1, "range": 0}


@dataclass(frozen=True)
class RegimeConfig:
    lookback_bars: int = 720  # 30 days of 1h bars
    trend_pct: float = 10.0
    crash_drawdown_pct: float = 20.0


def label_bars(bars: Sequence[Bar], cfg: RegimeConfig | None = None) -> list[str | None]:
    """Causal trend/crash label for every bar (None during the warm-up)."""
    cfg = cfg or RegimeConfig()
    closes = [b.close for b in bars]
    n = cfg.lookback_bars
    labels: list[str | None] = []
    for i, close in enumerate(closes):
        if i < n:
            labels.append(None)
            continue
        window = closes[i - n : i + 1]
        high = max(window)
        drawdown = (1.0 - close / high) * 100.0 if high > 0 else 0.0
        ret = (close / closes[i - n] - 1.0) * 100.0 if closes[i - n] > 0 else 0.0
        if drawdown >= cfg.crash_drawdown_pct:
            labels.append("crash")
        elif ret >= cfg.trend_pct:
            labels.append("bull")
        elif ret <= -cfg.trend_pct:
            labels.append("bear")
        else:
            labels.append("range")
    return labels


def window_regime(labels: Sequence[str | None]) -> str:
    """Most common label of a window; ties to the more severe one."""
    counts = Counter(x for x in labels if x is not None)
    if not counts:
        return "unlabelled"
    return max(counts, key=lambda k: (counts[k], SEVERITY[k]))


def regime_breakdown(window_returns_pct: Sequence[float], window_labels: Sequence[str]) -> dict:
    """Per-regime summary of window returns (percent)."""
    if len(window_returns_pct) != len(window_labels):
        raise ValueError("one label per window is required")
    groups: dict[str, list[float]] = {}
    for ret, label in zip(window_returns_pct, window_labels, strict=True):
        groups.setdefault(label, []).append(ret)
    out = {}
    for label, rets in groups.items():
        out[label] = {
            "windows": len(rets),
            "mean_return_pct": sum(rets) / len(rets),
            "median_return_pct": statistics.median(rets),
            "worst_return_pct": min(rets),
            "pct_profitable": sum(1 for r in rets if r > 0) / len(rets) * 100.0,
        }
    return out


def atr_percentile_regime(
    bars: Sequence[Bar], atr_period: int = 14, history: int = 100, high_vol_pct: float = 90.0
) -> tuple[str, float]:
    """Volatility regime of the last bar, as RealGridBot._detect_regime does."""
    recent = list(bars[-history:])
    if len(recent) < 30:
        return "normal", 50.0
    trs = [
        max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close))
        for p, b in pairwise(recent)
    ]
    if len(trs) < atr_period:
        return "normal", 50.0
    atrs = [sum(trs[i - atr_period : i]) / atr_period for i in range(atr_period, len(trs) + 1)]
    current = atrs[-1]
    pct = sum(1 for v in atrs if v < current) / len(atrs) * 100.0
    if pct >= 90:
        return "extreme", pct
    if pct >= high_vol_pct:
        return "high_vol", pct
    if pct < 25:
        return "low_vol", pct
    return "normal", pct
