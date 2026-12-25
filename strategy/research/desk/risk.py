"""Risk views of the quant desk: exposure, shocks, historic crisis windows and the mix of strategies.

A stress number is the loss of today's book under a stated shock. It is not a forecast. Research only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from models import cornish_fisher_var, equal_risk, ledoit_wolf

# (name, spot move, perpetual move, funding paid by shorts over the event as a fraction of notional)
SHOCKS = (
    ("all coins -30 %", -0.30, -0.30, 0.0),
    ("all coins -50 %", -0.50, -0.50, 0.0),
    ("all coins +30 %", 0.30, 0.30, 0.0),
    ("spot falls 10 % more than perpetuals", -0.30, -0.20, 0.0),
    ("funding -0.3 % a day for 7 days", 0.0, 0.0, 0.021),
)
CRISES = {
    "2018 bear": ("2018-01-06", "2018-02-05"),
    "covid crash": ("2020-02-20", "2020-03-16"),
    "May 2021": ("2021-05-08", "2021-05-24"),
    "LUNA": ("2022-05-04", "2022-05-13"),
    "FTX": ("2022-11-04", "2022-11-22"),
}

Positions = Sequence[tuple[str, str, float]]  # market, symbol, signed share of equity


def exposure(pos: Positions) -> dict:
    by_coin: dict[str, float] = {}
    for _, s, w in pos:
        by_coin[s] = by_coin.get(s, 0.0) + w
    top = max(by_coin, key=lambda s: abs(by_coin[s]), default=None)
    return {
        "gross": sum(abs(w) for _, _, w in pos),
        "net": sum(w for _, _, w in pos),
        "largest": (top, by_coin[top]) if top else None,
    }


def stress(pos: Positions) -> dict[str, float]:
    """Result of each shock as a fraction of equity (negative = loss)."""
    out = {}
    for name, spot, perp, funding in SHOCKS:
        out[name] = sum(
            w * (spot if m == "spot" else perp) + (w * funding if m == "perp" and w < 0 else 0) for m, _, w in pos
        )
    worst = max((abs(w) for _, _, w in pos), default=0.0)
    out["largest leg is worthless or doubles"] = -worst
    return out


def window_return(days: Sequence[str], returns: Sequence[float], first: str, last: str) -> float | None:
    """Compound return inside a window; None when the series does not cover all of it."""
    if not days or days[0] > first or days[-1] < last:
        return None
    g = 1.0
    for d, r in zip(days, returns, strict=True):
        if first <= d <= last:
            g *= 1.0 + r
    return g - 1.0


def crises(days: Sequence[str], returns: Sequence[float]) -> dict[str, float | None]:
    return {k: window_return(days, returns, a, b) for k, (a, b) in CRISES.items()}


def tail(returns: Sequence[float]) -> dict[str, float]:
    n = len(returns)
    mu = sum(returns) / n
    sd = math.sqrt(sum((r - mu) ** 2 for r in returns) / (n - 1))
    if sd == 0:
        return {"var95": 0.0, "var99": 0.0, "cvar95": 0.0}
    skew = sum((r - mu) ** 3 for r in returns) / n / sd**3
    kurt = sum((r - mu) ** 4 for r in returns) / n / sd**4 - 3
    cut = sorted(returns)[: max(1, n // 20)]
    return {
        "var95": cornish_fisher_var(mu, sd, skew, kurt),
        "var99": sorted(returns)[n // 100] * -1,
        "cvar95": -sum(cut) / len(cut),
    }


def mix(series: Mapping[str, Sequence[float]]) -> dict:
    """Equal-risk weights and correlations from equally long daily series."""
    names = [k for k, v in series.items() if any(v)]
    cov, shrink = ledoit_wolf([series[k] for k in names])
    w = equal_risk(cov)
    sd = [math.sqrt(cov[i][i]) for i in range(len(names))]
    pairs = [cov[i][j] / sd[i] / sd[j] for i in range(len(names)) for j in range(i)]
    return {
        "weights": dict(zip(names, w, strict=True)),
        "shrinkage": shrink,
        "mean_correlation": sum(pairs) / len(pairs) if pairs else None,
    }
