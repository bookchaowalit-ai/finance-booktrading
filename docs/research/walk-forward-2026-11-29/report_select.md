# Phase 4 Walk-Forward Validation Report

> Research tooling only — not investment advice. Read-only: no exchange credentials, no order placement, no mainnet execution anywhere in this code.

- Mode: `select`
- Windows: 33 (train=2160, test=720, step=720 bars)
- Costs: taker 5.0 bps, slippage 2.0 bps, funding fallback 1.0 bps/8h
- Risk gate: maxDD <= 25.0%, sharpe >= 0.0, profitable windows >= 40.0%, must beat spot: True

| Variant | Median OOS | Worst OOS | Max DD | Sharpe | PF | Win windows | Gate |
|---|---|---|---|---|---|---|---|
| **spot-buy-and-hold-after-costs** | 1.59% | -28.04% | 32.61% | 0.654 | 1.755 | 57.58% | baseline |
| select-best-on-train | -1.78% | -45.88% | 55.08% | 0.015 | 1.152 | 45.45% | **FAIL** |

## Significance (window returns as samples)

Deflated Sharpe corrects for 1 OOS-compared trial(s) (grid of 90). Samples: every 1. window (non-overlapping). Significance gate: max p off, min deflated Sharpe P off. Few windows give wide intervals; treat a non-significant result as unproven, not as zero edge.

p (t) and the Sharpe CI are corrected for lag-1 autocorrelation between windows; p (iid) and p (bootstrap) assume independent windows and overstate the evidence when it is positive.

| Variant | t | p (t) | p (iid) | p (bootstrap) | Sharpe 95% CI | Win rate 95% CI | Deflated Sharpe P |
|---|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 1.08 | 0.290 | 0.290 | 0.252 | -0.46 .. 1.76 | 41%..73% | - |
| select-best-on-train | 0.02 | 0.980 | 0.980 | 0.980 | -1.19 .. 1.22 | 30%..62% | 0.510 |

## Monte Carlo drawdown (trade-order bootstrap, 1000 paths)

| Variant | Trades | Observed DD | DD p50 | DD p95 | DD p99 | P(DD > limit) | Final return p5..p95 |
|---|---|---|---|---|---|---|---|
| select-best-on-train | 398 | 93.39% | 93.13% | 99.37% | 99.81% | 100.0% (limit 25%) | -98.69%..547.52% |

Risk of ruin: share of paths whose equity falls below 50% of the start.

## Tail risk (daily returns over non-overlapping OOS windows)

| Variant | Days | VaR 95% | CVaR 95% | VaR 99% | CVaR 99% | Worst day | P(ruin) |
|---|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 990 | 3.61% | 5.19% | 6.05% | 7.78% | 14.05% | - |
| select-best-on-train | 990 | 9.24% | 14.08% | 15.95% | 21.04% | 26.14% | 86.0% |

## Stress scenarios (last OOS window; shock at the bar nearest the middle where the strategy holds a position)

| Variant | Base | Crash -20% | Crash -35% | Flash -30% 24h | Pump +30% | Liquidations |
|---|---|---|---|---|---|---|
| select-best-on-train | 5.14% | -16.69% | -31.43% | -25.90% | 39.41% | 0 |

## Returns by market regime (per OOS window)

Causal label per bar over 720 bars: crash = 20% below the lookback high; bull / bear = lookback return >= +10% / <= -10%; else range. A window takes its most common label. Windows: bull 7, range 23, bear 2, crash 1.

| Variant | bull: mean / worst / win% | range: mean / worst / win% | bear: mean / worst / win% | crash: mean / worst / win% |
|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 19.90% / 0.54% / 100% | -0.19% / -17.29% / 52% | -6.68% / -9.50% / 0% | -28.04% / -28.04% / 0% |
| select-best-on-train | 12.30% / -41.18% / 57% | -5.25% / -45.88% / 43% | 21.74% / -22.85% / 50% | -4.14% / -4.14% / 0% |

## Expectancy and P&L attribution (closed trades, non-overlapping windows)

1R = average net loss of the losing trades (the strategy has no stop-loss, so there is no initial risk to measure R against). Gross = before slippage, fees, funding and the liquidation cap; net = gross - slippage - fees - funding + liquidation cap. Amounts in the backtest's quote currency, summed over windows that each start with the initial equity.

| Variant | Trades | Win rate | E / trade | E (R) | Gross | Slippage | Fees | Funding | Liq. cap | Net |
|---|---|---|---|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 33 | 58% | 283.24 | +0.31R | 9815.65 | 133.94 | 334.84 | 0.00 | 0.00 | 9346.87 |
| select-best-on-train | 398 | 37% | 1.16 | +0.00R | 20841.61 | 5577.63 | 13944.08 | 858.87 | 0.00 | 461.02 |
- `spot-buy-and-hold-after-costs` net by side: long 9346.87 (33); by exit: end_of_data 9346.87 (33)
- `select-best-on-train` net by side: long 16415.19 (291), short -15954.17 (107); by exit: end_of_data 15492.06 (17), signal_exit 12557.37 (325), signal_flip -27588.41 (56)
- `select-best-on-train` net by chosen variant: ema9/21-adx30-long_short-futuresx5 -4941.39 (2 windows), ema9/21-adx30-long_only-futuresx5 -4588.41 (1 windows), ema12/26-adx20-long_short-futuresx5 -4117.87 (1 windows), ema20/50-adx20-long_only-futuresx5 -3670.63 (3 windows), ema20/50-adx25-long_short-futuresx5 -2665.63 (3 windows), ema12/26-adx30-long_short-futuresx3 -1572.93 (1 windows), ema20/50-adx20-long_short-futuresx5 -727.31 (4 windows), ema9/21-adx20-long_only-spot -262.62 (2 windows), ema12/26-adx30-long_only-spot -155.14 (2 windows), ema9/21-adx30-long_only-spot -133.49 (1 windows), ema9/21-adx25-long_only-spot 24.00 (2 windows), ema20/50-adx30-long_only-spot 150.32 (2 windows), ema20/50-adx20-long_short-futuresx1 794.33 (1 windows), ema20/50-adx20-long_short-futuresx2 1055.96 (1 windows), ema20/50-adx20-long_only-spot 1065.31 (3 windows), ema12/26-adx30-long_short-futuresx5 7230.84 (1 windows), ema9/21-adx20-long_only-futuresx5 12975.70 (3 windows)

## Gate failure reasons

- `select-best-on-train`: median OOS return -1.78% does not beat spot baseline 1.59%; max drawdown 55.08% exceeds limit 25.00%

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
