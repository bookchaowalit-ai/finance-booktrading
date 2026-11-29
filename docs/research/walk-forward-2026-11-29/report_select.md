# Phase 4 Walk-Forward Validation Report

> Research tooling only — not investment advice. Read-only: no exchange credentials, no order placement, no mainnet execution anywhere in this code.

- Mode: `select`
- Windows: 33 (train=2160, test=720, step=720 bars)
- Costs: taker 5.0 bps, slippage 2.0 bps, funding fallback 1.0 bps/8h
- Risk gate: maxDD <= 25.0%, sharpe >= 0.0, profitable windows >= 40.0%, must beat spot: True

| Variant | Median OOS | Worst OOS | Max DD | Sharpe | PF | Win windows | Gate |
|---|---|---|---|---|---|---|---|
| **spot-buy-and-hold-after-costs** | 1.66% | -27.99% | 32.61% | 0.670 | 1.755 | 57.58% | baseline |
| select-best-on-train | -1.78% | -45.88% | 55.08% | 0.015 | 1.152 | 45.45% | **FAIL** |

## Significance (window returns as samples)

Deflated Sharpe corrects for 1 OOS-compared trial(s) (grid of 90). Samples: every 1. window (non-overlapping). Significance gate: max p off, min deflated Sharpe P off. Few windows give wide intervals; treat a non-significant result as unproven, not as zero edge.

p (t) is corrected for lag-1 autocorrelation between windows; p (iid) is not.

| Variant | t | p (t) | p (iid) | p (bootstrap) | Sharpe 95% CI | Win rate 95% CI | Deflated Sharpe P |
|---|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 1.10 | 0.278 | 0.278 | 0.239 | -0.44 .. 1.78 | 41%..73% | - |
| select-best-on-train | 0.02 | 0.980 | 0.980 | 0.980 | -1.19 .. 1.22 | 30%..62% | 0.510 |

## Monte Carlo drawdown (trade-order bootstrap, 1000 paths)

| Variant | Trades | Observed DD | DD p50 | DD p95 | DD p99 | P(DD > limit) | Final return p5..p95 |
|---|---|---|---|---|---|---|---|
| select-best-on-train | 398 | 96.27% | 95.69% | 99.68% | 99.90% | 100.0% (limit 25%) | -99.41%..282.04% |

## Gate failure reasons

- `select-best-on-train`: median OOS return -1.78% does not beat spot baseline 1.66%; max drawdown 55.08% exceeds limit 25.00%

## Selections per window (chosen on train slice only)

- window 0: `ema9/21-adx20-long_only-futuresx5`
- window 1: `ema9/21-adx25-long_only-spot`
- window 2: `ema9/21-adx25-long_only-spot`
- window 3: `ema20/50-adx20-long_only-spot`
- window 4: `ema20/50-adx20-long_only-futuresx5`
- window 5: `ema12/26-adx30-long_short-futuresx5`
- window 6: `ema9/21-adx30-long_only-futuresx5`
- window 7: `ema12/26-adx30-long_short-futuresx3`
- window 8: `ema20/50-adx20-long_short-futuresx2`
- window 9: `ema20/50-adx20-long_short-futuresx5`
- window 10: `ema20/50-adx20-long_only-spot`
- window 11: `ema9/21-adx20-long_only-spot`
- window 12: `ema9/21-adx20-long_only-spot`
- window 13: `ema9/21-adx20-long_only-futuresx5`
- window 14: `ema9/21-adx20-long_only-futuresx5`
- window 15: `ema20/50-adx20-long_short-futuresx5`
- window 16: `ema20/50-adx20-long_short-futuresx5`
- window 17: `ema20/50-adx30-long_only-spot`
- window 18: `ema12/26-adx30-long_only-spot`
- window 19: `ema9/21-adx30-long_only-spot`
- window 20: `ema12/26-adx30-long_only-spot`
- window 21: `ema20/50-adx25-long_short-futuresx5`
- window 22: `ema20/50-adx25-long_short-futuresx5`
- window 23: `ema20/50-adx25-long_short-futuresx5`
- window 24: `ema20/50-adx30-long_only-spot`
- window 25: `ema9/21-adx30-long_short-futuresx5`
- window 26: `ema9/21-adx30-long_short-futuresx5`
- window 27: `ema12/26-adx20-long_short-futuresx5`
- window 28: `ema20/50-adx20-long_only-futuresx5`
- window 29: `ema20/50-adx20-long_short-futuresx5`
- window 30: `ema20/50-adx20-long_only-futuresx5`
- window 31: `ema20/50-adx20-long_short-futuresx1`
- window 32: `ema20/50-adx20-long_only-spot`

---

*Research tooling only — not investment advice. Read-only: no exchange credentials, no order placement, no mainnet execution anywhere in this code.*
