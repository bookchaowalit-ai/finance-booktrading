#!/usr/bin/env python3
"""Statistical significance for walk-forward results (read-only research).

Spec (factor registry CR-10-03, CR-10-04, CR-10-09):

* CR-10-03 Significance: two-sided one-sample t-test of the mean return
  against zero (Student t, df = n - 1) plus a seeded bootstrap p-value of the
  same null (resampling the de-meaned returns).
* CR-10-04 Confidence interval: Sharpe ratio CI from the standard error of
  Lo (2002) / Mertens (2002), which corrects for skew and kurtosis:
  ``SE = sqrt((1 - skew*SR + (kurt - 1)/4 * SR^2) / (n - 1))`` on the
  per-period Sharpe, then annualized; win rate CI by the Wilson score
  interval.
* CR-10-09 Multiple testing: deflated Sharpe ratio (Bailey & Lopez de Prado,
  2014). The benchmark is the Sharpe expected from the best of N trials,
  ``SR0 = sqrt(V) * ((1 - g) * Z^-1(1 - 1/N) + g * Z^-1(1 - 1/(N e)))``
  with ``V`` the variance of the trial Sharpes and ``g`` the Euler-Mascheroni
  constant; the result is the probabilistic Sharpe ratio against ``SR0``.

All Sharpe inputs here are per period (not annualized) unless a function
says otherwise. Python standard library only. Places no orders, uses no
credentials, gives no investment advice.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from statistics import NormalDist

EULER_GAMMA = 0.5772156649015329
# Below this many samples the bootstrap null is too coarse to calibrate
# (e.g. two same-sign returns always give p ~ 0), so it is not reported.
MIN_BOOTSTRAP_N = 10
# A significance or deflated-Sharpe gate never passes on fewer samples.
MIN_GATE_SAMPLES = 10
_NORMAL = NormalDist()


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta (Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    d = tiny if abs(d) < tiny else d
    d = 1.0 / d
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_front = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    front = math.exp(ln_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t: float, df: float) -> float:
    """Two-sided p-value P(|T| >= |t|) for Student t with ``df`` degrees."""
    if df <= 0:
        raise ValueError("df must be positive")
    if math.isinf(t):
        return 0.0
    x = df / (df + t * t)
    return min(1.0, max(0.0, _betainc(df / 2.0, 0.5, x)))


# ---------------------------------------------------------------------------
# Moments
# ---------------------------------------------------------------------------


def _is_constant(returns: Sequence[float]) -> bool:
    # Exact check: rounding in sum()/n must not invent a spread for a
    # series whose values are all equal.
    return all(r == returns[0] for r in returns)


def _mean_sd(returns: Sequence[float]) -> tuple[float, float]:
    n = len(returns)
    mean = math.fsum(returns) / n
    if _is_constant(returns):
        return returns[0], 0.0
    var = math.fsum((r - mean) ** 2 for r in returns) / (n - 1)
    return mean, math.sqrt(max(var, 0.0))


def _skew_kurtosis(returns: Sequence[float]) -> tuple[float, float]:
    """Sample skewness and (non-excess) kurtosis; normal gives (0, 3)."""
    n = len(returns)
    if _is_constant(returns):
        return 0.0, 3.0
    mean = math.fsum(returns) / n
    m2 = math.fsum((r - mean) ** 2 for r in returns) / n
    if m2 <= 0.0:
        return 0.0, 3.0
    m3 = sum((r - mean) ** 3 for r in returns) / n
    m4 = sum((r - mean) ** 4 for r in returns) / n
    return m3 / m2**1.5, m4 / (m2 * m2)


def _per_period_sharpe(returns: Sequence[float]) -> float:
    mean, sd = _mean_sd(returns)
    return mean / sd if sd > 0.0 else 0.0


# ---------------------------------------------------------------------------
# CR-10-03 Significance
# ---------------------------------------------------------------------------


def t_test_mean(returns: Sequence[float]) -> dict:
    """One-sample t-test of mean return vs 0. Fewer than 2 samples -> p = 1."""
    n = len(returns)
    if n < 2:
        return {"t_stat": 0.0, "df": max(n - 1, 0), "p_value": 1.0}
    mean, sd = _mean_sd(returns)
    df = n - 1
    if sd == 0.0:
        if mean == 0.0:
            return {"t_stat": 0.0, "df": df, "p_value": 1.0}
        return {"t_stat": math.copysign(math.inf, mean), "df": df, "p_value": 0.0}
    t = mean / (sd / math.sqrt(n))
    return {"t_stat": t, "df": df, "p_value": student_t_two_sided_p(t, df)}


def bootstrap_mean_pvalue(returns: Sequence[float], n_boot: int = 2000, seed: int = 0) -> float | None:
    """Two-sided bootstrap p-value of mean = 0 (resample de-meaned returns).

    None below ``MIN_BOOTSTRAP_N`` samples: use the t-test p-value instead.
    """
    n = len(returns)
    if n < MIN_BOOTSTRAP_N or n_boot < 1:
        return None
    mean = sum(returns) / n
    centered = [r - mean for r in returns]
    rng = random.Random(seed)
    target = abs(mean)
    hits = 0
    for _ in range(n_boot):
        m = sum(rng.choice(centered) for _ in range(n)) / n
        if abs(m) >= target - 1e-15:
            hits += 1
    return (hits + 1) / (n_boot + 1)


# ---------------------------------------------------------------------------
# CR-10-04 Confidence intervals
# ---------------------------------------------------------------------------


def _sharpe_se(sr: float, n: float, skew: float, kurtosis: float) -> float:
    inner = 1.0 - skew * sr + (kurtosis - 1.0) / 4.0 * sr * sr
    return math.sqrt(max(inner, 0.0) / (n - 1))


def sharpe_ci(
    returns: Sequence[float],
    periods_per_year: float,
    confidence: float = 0.95,
    effective_n: float | None = None,
) -> dict | None:
    """Annualized Sharpe with a skew/kurtosis-aware CI. None below 3 samples.

    ``effective_n`` (autocorrelation-adjusted) widens the interval when the
    samples are positively correlated.
    """
    n = len(returns)
    if n < 3:
        return None
    sr = _per_period_sharpe(returns)
    skew, kurt = _skew_kurtosis(returns)
    n_se = n if effective_n is None else max(2.0, min(float(n), effective_n))
    se = _sharpe_se(sr, n_se, skew, kurt)
    z = _NORMAL.inv_cdf(0.5 + confidence / 2.0)
    scale = math.sqrt(periods_per_year)
    return {
        "sharpe": sr * scale,
        "se": se * scale,
        "low": (sr - z * se) * scale,
        "high": (sr + z * se) * scale,
        "confidence": confidence,
    }


def wilson_interval(wins: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a win rate. No samples -> (0, 1)."""
    if n <= 0:
        return 0.0, 1.0
    z = _NORMAL.inv_cdf(0.5 + confidence / 2.0)
    p = wins / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


# ---------------------------------------------------------------------------
# CR-10-09 Multiple testing
# ---------------------------------------------------------------------------


def probabilistic_sharpe(sr: float, sr_benchmark: float, n: float, skew: float, kurtosis: float) -> float:
    """P(true Sharpe > benchmark) given an observed per-period Sharpe."""
    if n < 2:
        return 0.5
    se = _sharpe_se(sr, n, skew, kurtosis)
    if se == 0.0:
        return 1.0 if sr > sr_benchmark else (0.5 if sr == sr_benchmark else 0.0)
    return _NORMAL.cdf((sr - sr_benchmark) / se)


def expected_max_sharpe(trial_sharpes: Sequence[float]) -> float:
    """Expected best per-period Sharpe among N skill-less trials. N < 2 -> 0."""
    n = len(trial_sharpes)
    if n < 2:
        return 0.0
    mean = sum(trial_sharpes) / n
    var = sum((s - mean) ** 2 for s in trial_sharpes) / (n - 1)
    if var <= 0.0:
        return 0.0
    q1 = _NORMAL.inv_cdf(1.0 - 1.0 / n)
    q2 = _NORMAL.inv_cdf(1.0 - 1.0 / (n * math.e))
    return math.sqrt(var) * ((1.0 - EULER_GAMMA) * q1 + EULER_GAMMA * q2)


def deflated_sharpe(returns: Sequence[float], trial_sharpes: Sequence[float], effective_n: float | None = None) -> dict:
    """Deflated Sharpe ratio of ``returns`` given every trial's per-period Sharpe.

    ``trial_sharpes`` must include the selected strategy itself; one trial
    means no deflation (the benchmark is 0). ``effective_n`` (from the
    autocorrelation correction) replaces the raw count in the Sharpe
    standard error when given, so correlated windows widen the uncertainty.
    """
    n = len(returns)
    sr = _per_period_sharpe(returns) if n >= 2 else 0.0
    skew, kurt = _skew_kurtosis(returns) if n >= 2 else (0.0, 3.0)
    sr0 = expected_max_sharpe(trial_sharpes)
    n_eff = n if effective_n is None else max(2.0, min(float(n), effective_n))
    return {
        "sharpe_per_period": sr,
        "benchmark_per_period": sr0,
        "num_trials": len(trial_sharpes),
        "effective_n": n_eff,
        "psr_vs_zero": probabilistic_sharpe(sr, 0.0, n_eff, skew, kurt),
        "probability": probabilistic_sharpe(sr, sr0, n_eff, skew, kurt),
    }


# ---------------------------------------------------------------------------
# One-call summary used by walk_forward.py
# ---------------------------------------------------------------------------


def lag1_autocorr(returns: Sequence[float]) -> float:
    """Lag-1 autocorrelation; 0 below 3 samples or with zero variance."""
    n = len(returns)
    if n < 3 or _is_constant(returns):
        return 0.0
    mean = math.fsum(returns) / n
    den = math.fsum((r - mean) ** 2 for r in returns)
    if den <= 0.0:
        return 0.0
    num = sum((returns[i] - mean) * (returns[i - 1] - mean) for i in range(1, n))
    return max(-1.0, min(1.0, num / den))


def autocorr_adjusted_t_test(returns: Sequence[float]) -> dict:
    """t-test with an AR(1) correction for positively autocorrelated samples.

    Consecutive OOS windows in one market regime are not independent. With
    lag-1 autocorrelation rho > 0 the variance of the mean grows by
    (1 + rho) / (1 - rho), so t shrinks by sqrt((1 - rho) / (1 + rho)) and
    the effective sample size is n (1 - rho) / (1 + rho). Negative rho is
    not used to make a result look stronger.
    """
    base = t_test_mean(returns)
    n = len(returns)
    rho = lag1_autocorr(returns)
    if n < 2 or rho <= 0.0 or math.isinf(base["t_stat"]):
        return {**base, "p_value_iid": base["p_value"], "lag1_autocorr": rho, "effective_n": float(n)}
    rho = min(rho, 0.99)
    factor = (1.0 - rho) / (1.0 + rho)
    n_eff = max(2.0, n * factor)
    t_adj = base["t_stat"] * math.sqrt(factor)
    return {
        "t_stat": t_adj,
        "df": n_eff - 1.0,
        "p_value": student_t_two_sided_p(t_adj, n_eff - 1.0),
        "p_value_iid": base["p_value"],
        "lag1_autocorr": rho,
        "effective_n": n_eff,
    }


def summarize(
    returns: Sequence[float],
    periods_per_year: float,
    n_boot: int = 2000,
    seed: int = 0,
) -> dict:
    """Significance + CIs for one return series (fractions, not percent).

    ``p_value`` is the autocorrelation-adjusted t-test; ``p_value_iid`` the
    plain one. Non-finite input gives ``valid: False`` and no statistics.
    """
    n = len(returns)
    if not all(math.isfinite(r) for r in returns):
        return {
            "n": n,
            "valid": False,
            "t_stat": None,
            "p_value": None,
            "p_value_iid": None,
            "lag1_autocorr": None,
            "effective_n": None,
            "bootstrap_p_value": None,
            "sharpe_ci": None,
            "win_rate": None,
            "win_rate_ci": None,
        }
    t = autocorr_adjusted_t_test(returns)
    wins = sum(1 for r in returns if r > 0)
    low, high = wilson_interval(wins, n)
    return {
        "n": n,
        "valid": True,
        "mean": sum(returns) / n if n else 0.0,
        "t_stat": t["t_stat"],
        "p_value": t["p_value"],
        "p_value_iid": t["p_value_iid"],
        "lag1_autocorr": t["lag1_autocorr"],
        "effective_n": t["effective_n"],
        "bootstrap_p_value": bootstrap_mean_pvalue(returns, n_boot, seed),
        "sharpe_ci": sharpe_ci(returns, periods_per_year, effective_n=t["effective_n"]),
        # The bootstrap resamples windows independently; with positive
        # autocorrelation it overstates the evidence (use p_value instead).
        "bootstrap_assumes_iid": t["lag1_autocorr"] > 0.0,
        "win_rate": wins / n if n else 0.0,
        "win_rate_ci": [low, high],
    }


def per_period_sharpe(returns: Sequence[float]) -> float:
    """Public per-period Sharpe (sample sd); 0 below 2 samples or zero sd."""
    return _per_period_sharpe(returns) if len(returns) >= 2 else 0.0
