"""Performance, evidence and risk statistics of the long-run desk. Monthly returns as fractions, standard library."""

from __future__ import annotations

import math
import random
import sys
from collections.abc import Sequence
from pathlib import Path
from statistics import NormalDist

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import itertools

from models import stationary_bootstrap

_N = NormalDist()


def excess(returns: Sequence[float], bills: Sequence[float]) -> list[float]:
    return [a - b for a, b in zip(returns, bills, strict=True)]


def sharpe(x: Sequence[float]) -> float:
    """Yearly Sharpe ratio of monthly excess returns; 0 for a constant series."""
    n = len(x)
    if n < 2:
        return 0.0
    m = math.fsum(x) / n
    var = math.fsum((v - m) ** 2 for v in x) / (n - 1)
    return m / math.sqrt(var) * math.sqrt(12) if var > 1e-18 else 0.0


def alpha(y: Sequence[float], x: Sequence[float], lags: int = 12) -> dict:
    """y = a + b x + e with Newey-West (Bartlett) errors: yearly alpha, its t, beta."""
    n = len(y)
    mx, my = math.fsum(x) / n, math.fsum(y) / n
    dx = [v - mx for v in x]
    sxx = math.fsum(v * v for v in dx)
    if sxx <= 1e-18 or n <= lags + 2:
        return {"alpha": my * 12, "t": 0.0, "beta": 0.0}
    b = math.fsum(d * v for d, v in zip(dx, y, strict=True)) / sxx
    a = my - b * mx
    # The alpha estimate is a weighted sum of the errors with weights 1/n - mx dx / sxx.
    s = [(1.0 / n - mx * d / sxx) * (v - a - b * u) for d, u, v in zip(dx, x, y, strict=True)]
    var = math.fsum(v * v for v in s)
    for k in range(1, lags + 1):
        var += 2.0 * (1.0 - k / (lags + 1)) * math.fsum(p * q for p, q in zip(s[k:], s, strict=False))
    var *= n / (n - 2)
    return {"alpha": a * 12, "t": a / math.sqrt(var) if var > 1e-24 else 0.0, "beta": b}


def drawdown(returns: Sequence[float]) -> tuple[float, int]:
    """Largest loss from a peak (positive) and the longest stretch of months below a peak."""
    x = peak = 1.0
    worst, under, longest = 0.0, 0, 0
    for r in returns:
        x *= 1.0 + r
        if x >= peak:
            peak, under = x, 0
        else:
            under += 1
            longest = max(longest, under)
            worst = max(worst, 1.0 - x / peak)
    return worst, longest


def summary(returns: Sequence[float], bills: Sequence[float]) -> dict:
    n = len(returns)
    grown = math.prod(1.0 + r for r in returns)
    m = math.fsum(returns) / n
    dd, under = drawdown(returns)
    return {
        "cagr": grown ** (12 / n) - 1.0 if grown > 0 else -1.0,
        "vol": math.sqrt(math.fsum((r - m) ** 2 for r in returns) / (n - 1) * 12),
        "sharpe": sharpe(excess(returns, bills)),
        "max_drawdown": dd,
        "months_under_water": under,
        "worst_month": min(returns),
    }


def drawdown_risk(
    returns: Sequence[float], months: int = 120, limit: float = 0.30, sims: int = 1000, seed: int = 7
) -> dict:
    """Chance of a fall beyond ``limit`` within ``months``, and the median and 95 % worst fall (12-month blocks)."""
    rng = random.Random(seed)
    n = len(returns)
    if n < months:
        raise ValueError(f"{n} months of history cannot fill paths of {months}")
    falls = []
    for _ in range(sims):
        path = stationary_bootstrap(n, 12, rng)[:months]
        falls.append(drawdown([returns[i] for i in path])[0])
    falls.sort()
    return {
        "chance": sum(f > limit for f in falls) / sims,
        "median": falls[sims // 2],
        "worst_5pct": falls[int(0.95 * sims)],
    }


def blocks_won(a: Sequence[float], b: Sequence[float], size: int = 120) -> tuple[int, int]:
    """In how many full blocks of ``size`` months the Sharpe of a is above that of b."""
    k = len(a) // size
    return sum(sharpe(a[j * size : (j + 1) * size]) > sharpe(b[j * size : (j + 1) * size]) for j in range(k)), k


def correlation(x: Sequence[float], y: Sequence[float]) -> float:
    mx, my = math.fsum(x) / len(x), math.fsum(y) / len(y)
    c = math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    d = math.sqrt(math.fsum((a - mx) ** 2 for a in x) * math.fsum((b - my) ** 2 for b in y))
    return c / d if d else 0.0


# ------------------------------------------------------------------ value at risk


def chi2_1_sf(x: float) -> float:
    """P(chi-square with one degree of freedom > x)."""
    return math.erfc(math.sqrt(max(x, 0.0) / 2.0))


def _ll(k: int, n: int, p: float) -> float:
    return (k * math.log(p) if k else 0.0) + ((n - k) * math.log(1 - p) if n > k else 0.0)


def kupiec(breaches: int, n: int, p: float) -> float:
    """p-value of the unconditional coverage test (Kupiec 1995)."""
    return chi2_1_sf(-2.0 * (_ll(breaches, n, p) - _ll(breaches, n, breaches / n)))


def christoffersen(hits: Sequence[bool]) -> float:
    """p-value of the independence test: does a breach today change the chance of one tomorrow (1998)?"""
    c = [[0, 0], [0, 0]]
    for a, b in itertools.pairwise(hits):
        c[a][b] += 1
    n0, n1 = sum(c[0]), sum(c[1])
    if not n1 or not n0:
        return 1.0
    pooled = (c[0][1] + c[1][1]) / (n0 + n1)
    own = _ll(c[0][1], n0, c[0][1] / n0) + _ll(c[1][1], n1, c[1][1] / n1)
    return chi2_1_sf(-2.0 * (_ll(c[0][1] + c[1][1], n0 + n1, pooled) - own))


def quantile_loss(ret: float, var: float, p: float) -> float:
    """Pinball loss of a VaR forecast (positive number) for the p-quantile of returns."""
    u = ret + var
    return u * p if u >= 0 else u * (p - 1.0)
