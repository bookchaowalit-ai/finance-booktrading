"""Mathematical models of the quant desk, standard library only.

Every function is a direct implementation of a published equation. The id in each docstring is its row
in ``registry/models.json``, which holds the source, the assumptions and the test that proves it.
Research only, not investment advice.
"""

from __future__ import annotations

import itertools
import math
import random
import statistics
from collections.abc import Callable, Sequence
from statistics import NormalDist

_N = NormalDist()
Matrix = list[list[float]]


# ------------------------------------------------------------------ evidence


def pbo_cscv(trials: Sequence[Sequence[float]], blocks: int = 10) -> dict:
    """MM-02 probability of backtest overfitting by combinatorially symmetric cross-validation.

    ``trials[k]`` is the return series of variant k, all on the same days. The days are cut into S equal
    blocks; for each choice of S/2 blocks as in-sample, the best in-sample Sharpe is ranked out of sample:
    omega = rank / (K + 1), lambda = ln(omega / (1 - omega)). PBO is the share of splits with lambda <= 0,
    that is, the winner landing in the lower half out of sample.
    """
    k, n = len(trials), min(len(t) for t in trials)
    if k < 2 or blocks < 2 or blocks % 2 or n < 2 * blocks:
        raise ValueError("need 2+ trials, an even number of blocks and 2+ days per block")
    if any(len(t) != n for t in trials):
        raise ValueError("trials must cover the same days")
    size = n // blocks
    # Sharpe only needs each block's count, sum and sum of squares.
    parts = [
        [(sum(t[b * size : (b + 1) * size]), sum(r * r for r in t[b * size : (b + 1) * size])) for b in range(blocks)]
        for t in trials
    ]

    def sharpe(k: int, chosen: Sequence[int]) -> float:
        m = size * len(chosen)
        s = math.fsum(parts[k][b][0] for b in chosen)
        q = math.fsum(parts[k][b][1] for b in chosen)
        var = (q - s * s / m) / (m - 1)
        return s / m / math.sqrt(var) if var > 1e-18 else 0.0

    logits, losses = [], 0
    for ins in itertools.combinations(range(blocks), blocks // 2):
        out = [b for b in range(blocks) if b not in ins]
        best = max(range(k), key=lambda j: sharpe(j, ins))
        oos = [sharpe(j, out) for j in range(k)]
        # Ties share the average rank, so identical variants score one half, not zero.
        rank = sum(1 for x in oos if x < oos[best]) + (sum(1 for x in oos if x == oos[best]) + 1) / 2
        w = rank / (k + 1)
        logits.append(math.log(w / (1 - w)))
        losses += oos[best] < 0
    return {
        "pbo": sum(1 for x in logits if x <= 0) / len(logits),
        "splits": len(logits),
        "prob_oos_loss": losses / len(logits),
        "median_logit": statistics.median(logits),
    }


def stationary_bootstrap(n: int, mean_block: float, rng: random.Random) -> list[int]:
    """MM-03 one resample of indices 0..n-1: blocks of geometric length (mean ``mean_block``), wrapped."""
    if n < 1 or mean_block < 1:
        raise ValueError("need n >= 1 and mean_block >= 1")
    out, i, p = [], rng.randrange(n), 1.0 / mean_block
    for _ in range(n):
        out.append(i)
        i = rng.randrange(n) if rng.random() < p else (i + 1) % n
    return out


def bootstrap_ci(
    stat: Callable[[Sequence[int]], float],
    n: int,
    mean_block: float = 10,
    sims: int = 1000,
    seed: int = 0,
    level: float = 0.95,
) -> tuple[float, float]:
    """MM-03 percentile interval of ``stat(indices)`` under the stationary bootstrap."""
    rng = random.Random(seed)
    vals = sorted(stat(stationary_bootstrap(n, mean_block, rng)) for _ in range(sims))
    lo = (1 - level) / 2
    return vals[int(lo * (sims - 1))], vals[math.ceil((1 - lo) * (sims - 1))]


# ------------------------------------------------------------------ covariance and portfolios


def covariance(series: Sequence[Sequence[float]]) -> Matrix:
    """Maximum-likelihood covariance (divides by n) of equally long return series."""
    n = len(series[0])
    mu = [math.fsum(s) / n for s in series]
    d = [[x - m for x in s] for s, m in zip(series, mu, strict=True)]
    return [[math.fsum(a * b for a, b in zip(x, y, strict=True)) / n for y in d] for x in d]


def ledoit_wolf(series: Sequence[Sequence[float]]) -> tuple[Matrix, float]:
    """MM-04 covariance shrunk towards (average variance) x identity; returns (matrix, intensity).

    Sigma = delta * mu * I + (1 - delta) * S, delta = b^2 / d^2 with d^2 = ||S - mu I||^2 / p and
    b^2 = min(d^2, (1/n^2) sum_t ||x_t x_t' - S||^2 / p).
    """
    p, n = len(series), len(series[0])
    s = covariance(series)
    mu = sum(s[i][i] for i in range(p)) / p
    d2 = sum((s[i][j] - (mu if i == j else 0)) ** 2 for i in range(p) for j in range(p)) / p
    if d2 <= 0:
        return s, 1.0
    means = [math.fsum(x) / n for x in series]
    b2 = 0.0
    for t in range(n):
        x = [series[i][t] - means[i] for i in range(p)]
        b2 += sum((x[i] * x[j] - s[i][j]) ** 2 for i in range(p) for j in range(p)) / p
    delta = min(1.0, b2 / n**2 / d2)
    return [[(1 - delta) * s[i][j] + (delta * mu if i == j else 0) for j in range(p)] for i in range(p)], delta


def solve(a: Matrix, b: Sequence[float]) -> list[float]:
    """Linear system by Gaussian elimination with partial pivoting."""
    n = len(a)
    m = [[*row, y] for row, y in zip(a, b, strict=True)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[piv][c]) < 1e-300:
            raise ValueError("singular matrix")
        m[c], m[piv] = m[piv], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            for k in range(c, n + 1):
                m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in reversed(range(n)):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def min_variance(cov: Matrix) -> list[float]:
    """MM-05 fully invested minimum-variance weights, S^-1 1 / (1' S^-1 1). Shorts are allowed."""
    z = solve(cov, [1.0] * len(cov))
    return [v / sum(z) for v in z]


def equal_risk(cov: Matrix, tol: float = 1e-12, max_iter: int = 10_000) -> list[float]:
    """MM-06 long-only weights where every asset adds the same risk: w_i (S w)_i equal for all i.

    Cyclical coordinate descent on 0.5 x'Sx - (1/p) sum ln x_i, then normalised to sum 1.
    """
    p = len(cov)
    x = [1 / math.sqrt(cov[i][i]) for i in range(p)]
    for _ in range(max_iter):
        moved = 0.0
        for i in range(p):
            b = sum(cov[i][j] * x[j] for j in range(p) if j != i)
            new = (-b + math.sqrt(b * b + 4 * cov[i][i] / p)) / (2 * cov[i][i])
            moved = max(moved, abs(new - x[i]) / x[i])
            x[i] = new
        if moved < tol:
            break
    return [v / sum(x) for v in x]


# ------------------------------------------------------------------ volatility and dynamics


def ewma_vol(returns: Sequence[float], lam: float = 0.94) -> float:
    """MM-07 volatility after the last return: s2_t = lam s2_(t-1) + (1 - lam) r_t^2, seeded with r_1^2."""
    s2 = returns[0] ** 2
    for r in returns[1:]:
        s2 = lam * s2 + (1 - lam) * r * r
    return math.sqrt(s2)


def ols(x: Sequence[Sequence[float]], y: Sequence[float]) -> list[float]:
    """Least squares with an intercept in front: solves (X'X) b = X'y."""
    rows = [[1.0, *r] for r in x]
    p = len(rows[0])
    xtx = [[math.fsum(r[i] * r[j] for r in rows) for j in range(p)] for i in range(p)]
    return solve(xtx, [math.fsum(r[i] * v for r, v in zip(rows, y, strict=True)) for i in range(p)])


def har_features(rv: Sequence[float], t: int) -> list[float]:
    """Daily, weekly (5) and monthly (22) mean realised variance ending at t."""
    return [rv[t], sum(rv[t - 4 : t + 1]) / 5, sum(rv[t - 21 : t + 1]) / 22]


def har_fit(rv: Sequence[float]) -> list[float]:
    """MM-08 HAR-RV: RV_(t+1) = b0 + b1 RV_day + b2 RV_week + b3 RV_month + e."""
    if len(rv) < 40:
        raise ValueError("HAR needs at least 40 observations")
    ts = range(21, len(rv) - 1)
    return ols([har_features(rv, t) for t in ts], [rv[t + 1] for t in ts])


def har_forecast(rv: Sequence[float], beta: Sequence[float]) -> float:
    """MM-08 next-day variance, floored at zero because a linear model can go below it."""
    return max(0.0, beta[0] + sum(b * f for b, f in zip(beta[1:], har_features(rv, len(rv) - 1), strict=True)))


def half_life(x: Sequence[float]) -> float | None:
    """MM-09 mean-reversion half-life in periods from x_(t+1) = a + b x_t + e; None when b is outside (0, 1)."""
    b = ols([[v] for v in x[:-1]], x[1:])[1]
    return -math.log(2) / math.log(b) if 0 < b < 1 else None


# ------------------------------------------------------------------ costs and execution


def corwin_schultz(high: Sequence[float], low: Sequence[float]) -> float:
    """MM-10 mean bid-ask spread (fraction) from daily highs and lows; negative two-day estimates count as 0."""
    k, est = 3 - 2 * math.sqrt(2), []
    for t in range(len(high) - 1):
        beta = math.log(high[t] / low[t]) ** 2 + math.log(high[t + 1] / low[t + 1]) ** 2
        gamma = math.log(max(high[t], high[t + 1]) / min(low[t], low[t + 1])) ** 2
        alpha = (math.sqrt(2 * beta) - math.sqrt(beta)) / k - math.sqrt(gamma / k)
        est.append(max(0.0, 2 * (math.exp(alpha) - 1) / (1 + math.exp(alpha))))
    return sum(est) / len(est)


def amihud(returns: Sequence[float], volume: Sequence[float]) -> float:
    """MM-11 illiquidity: mean of |return| / traded value, over the days that traded."""
    v = [abs(r) / q for r, q in zip(returns, volume, strict=True) if q > 0]
    return sum(v) / len(v)


def sqrt_impact(order: float, daily_volume: float, daily_vol: float, y: float = 1.0) -> float:
    """MM-12 square-root law: expected impact (fraction) = Y sigma sqrt(Q / V)."""
    return y * daily_vol * math.sqrt(order / daily_volume)


def almgren_chriss(shares: float, steps: int, tau: float, sigma: float, eta: float, gamma: float, lam: float):
    """MM-13 holdings x_0..x_N of the optimal liquidation: x_j = X sinh(k (T - t_j)) / sinh(k T).

    k solves cosh(k tau) = 1 + k~^2 tau^2 / 2 with k~^2 = lam sigma^2 / (eta - gamma tau / 2). ``lam`` = 0
    gives equal slices. Temporary impact is eta x rate, permanent impact gamma x rate.
    """
    eta_t = eta - gamma * tau / 2
    if eta_t <= 0:
        raise ValueError("temporary impact must exceed gamma * tau / 2")
    k2 = lam * sigma**2 / eta_t
    if k2 == 0:
        return [shares * (1 - j / steps) for j in range(steps + 1)]
    k = math.acosh(1 + k2 * tau**2 / 2) / tau
    # exp form: sinh overflows for urgent schedules.
    total = k * steps * tau
    return [
        shares * math.exp(-k * j * tau) * (1 - math.exp(-2 * (total - k * j * tau))) / (1 - math.exp(-2 * total))
        for j in range(steps + 1)
    ]


# ------------------------------------------------------------------ sizing and loss


def kelly(mean: float, variance: float, fraction: float = 1.0, cap: float = math.inf) -> float:
    """MM-14 growth-optimal leverage mean / variance (excess mean), times a fraction, never above ``cap``, never short."""
    return max(0.0, min(cap, fraction * mean / variance)) if variance > 0 else 0.0


def drift_free_max_drawdown(sigma: float, periods: float) -> float:
    """MM-15 expected maximum drawdown of a driftless Brownian motion: sqrt(pi / 2) sigma sqrt(T)."""
    return math.sqrt(math.pi / 2) * sigma * math.sqrt(periods)


def cornish_fisher_var(mean: float, sd: float, skew: float, excess_kurtosis: float, level: float = 0.95) -> float:
    """MM-16 loss (positive) at ``level`` with the normal quantile corrected for skew and fat tails."""
    z = _N.inv_cdf(1 - level)
    s, k = skew, excess_kurtosis
    zc = z + (z * z - 1) * s / 6 + (z**3 - 3 * z) * k / 24 - (2 * z**3 - 5 * z) * s * s / 36
    return -(mean + zc * sd)


# ------------------------------------------------------------------ pricing


def black_scholes(spot: float, strike: float, years: float, rate: float, vol: float, call: bool = True) -> dict:
    """MM-17 European option value and greeks (no dividend). Vega and rho are per 1.00 of vol and rate."""
    if min(spot, strike, years, vol) <= 0:
        raise ValueError("spot, strike, years and vol must be positive")
    rt = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / rt
    d2, df, sign = d1 - rt, math.exp(-rate * years), 1 if call else -1
    pdf = _N.pdf(d1)
    return {
        "price": sign * (spot * _N.cdf(sign * d1) - strike * df * _N.cdf(sign * d2)),
        "delta": sign * _N.cdf(sign * d1),
        "gamma": pdf / (spot * rt),
        "vega": spot * pdf * math.sqrt(years),
        "theta": -spot * pdf * vol / (2 * math.sqrt(years)) - sign * rate * strike * df * _N.cdf(sign * d2),
        "rho": sign * strike * years * df * _N.cdf(sign * d2),
    }


def implied_vol(price: float, spot: float, strike: float, years: float, rate: float, call: bool = True) -> float | None:
    """MM-17 inverse by bisection; None when no volatility in (1e-6, 10) gives the price."""
    lo, hi = 1e-6, 10.0

    def f(v: float) -> float:
        return black_scholes(spot, strike, years, rate, v, call)["price"] - price

    if f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    return (lo + hi) / 2


def carry_return(spot0: float, spot1: float, perp0: float, perp1: float, funding: float, capital: float = 1.5) -> float:
    """MM-18 one-period return on capital of spot long against perpetual short of equal notional.

    (spot return - perpetual return + funding received) / capital, capital in units of the notional.
    """
    return (spot1 / spot0 - perp1 / perp0 + funding) / capital
