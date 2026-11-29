# Phase 4 Walk-Forward Validation Report

> Research tooling only — not investment advice. Read-only: no exchange credentials, no order placement, no mainnet execution anywhere in this code.

- Mode: `fixed`
- Windows: 33 (train=2160, test=720, step=720 bars)
- Costs: taker 5.0 bps, slippage 2.0 bps, funding fallback 1.0 bps/8h
- Risk gate: maxDD <= 25.0%, sharpe >= 0.0, profitable windows >= 40.0%, must beat spot: True

| Variant | Median OOS | Worst OOS | Max DD | Sharpe | PF | Win windows | Gate |
|---|---|---|---|---|---|---|---|
| **spot-buy-and-hold-after-costs** | 1.66% | -27.99% | 32.61% | 0.670 | 1.755 | 57.58% | baseline |
| ema9/21-adx20-long_only-spot | -2.27% | -11.21% | 15.71% | 0.157 | 1.209 | 45.45% | **FAIL** |
| ema9/21-adx20-long_only-futuresx1 | -2.62% | -11.23% | 15.72% | 0.059 | 1.209 | 45.45% | **FAIL** |
| ema9/21-adx20-long_only-futuresx2 | -5.38% | -22.04% | 29.59% | 0.011 | 1.196 | 45.45% | **FAIL** |
| ema9/21-adx20-long_only-futuresx3 | -8.26% | -32.24% | 41.69% | -0.039 | 1.183 | 45.45% | **FAIL** |
| ema9/21-adx20-long_only-futuresx5 | -14.28% | -50.41% | 61.07% | -0.143 | 1.158 | 45.45% | **FAIL** |
| ema9/21-adx20-long_short-spot | -2.27% | -11.21% | 15.71% | 0.157 | 1.209 | 45.45% | **FAIL** |
| ema9/21-adx20-long_short-futuresx1 | -3.10% | -16.46% | 25.11% | -0.939 | 1.007 | 36.36% | **FAIL** |
| ema9/21-adx20-long_short-futuresx2 | -7.11% | -31.19% | 44.27% | -1.013 | 0.997 | 33.33% | **FAIL** |
| ema9/21-adx20-long_short-futuresx3 | -11.88% | -44.12% | 58.82% | -1.079 | 0.990 | 30.30% | **FAIL** |
| ema9/21-adx20-long_short-futuresx5 | -23.09% | -64.76% | 78.06% | -1.198 | 0.978 | 27.27% | **FAIL** |
| ema9/21-adx25-long_only-spot | -2.80% | -17.44% | 20.79% | -0.375 | 1.042 | 36.36% | **FAIL** |
| ema9/21-adx25-long_only-futuresx1 | -2.82% | -17.45% | 20.80% | -0.455 | 1.042 | 33.33% | **FAIL** |
| ema9/21-adx25-long_only-futuresx2 | -5.73% | -32.40% | 37.72% | -0.484 | 1.036 | 33.33% | **FAIL** |
| ema9/21-adx25-long_only-futuresx3 | -8.73% | -45.11% | 51.38% | -0.516 | 1.029 | 33.33% | **FAIL** |
| ema9/21-adx25-long_only-futuresx5 | -14.92% | -64.75% | 71.07% | -0.591 | 1.015 | 33.33% | **FAIL** |
| ema9/21-adx25-long_short-spot | -2.80% | -17.44% | 20.79% | -0.375 | 1.042 | 36.36% | **FAIL** |
| ema9/21-adx25-long_short-futuresx1 | -4.00% | -17.60% | 29.03% | -0.950 | 0.987 | 33.33% | **FAIL** |
| ema9/21-adx25-long_short-futuresx2 | -8.07% | -33.08% | 48.92% | -1.041 | 0.976 | 30.30% | **FAIL** |
| ema9/21-adx25-long_short-futuresx3 | -12.30% | -46.48% | 62.98% | -1.129 | 0.967 | 30.30% | **FAIL** |
| ema9/21-adx25-long_short-futuresx5 | -21.43% | -67.45% | 80.48% | -1.295 | 0.951 | 24.24% | **FAIL** |
| ema9/21-adx30-long_only-spot | -1.30% | -10.86% | 12.79% | 0.285 | 1.293 | 39.39% | **FAIL** |
| ema9/21-adx30-long_only-futuresx1 | -1.30% | -10.88% | 12.81% | 0.226 | 1.293 | 39.39% | **FAIL** |
| ema9/21-adx30-long_only-futuresx2 | -2.69% | -20.86% | 24.26% | 0.204 | 1.281 | 39.39% | **FAIL** |
| ema9/21-adx30-long_only-futuresx3 | -4.16% | -29.99% | 34.45% | 0.182 | 1.268 | 39.39% | **FAIL** |
| ema9/21-adx30-long_only-futuresx5 | -7.34% | -45.88% | 51.50% | 0.133 | 1.244 | 39.39% | **FAIL** |
| ema9/21-adx30-long_short-spot | -1.30% | -10.86% | 12.79% | 0.285 | 1.293 | 39.39% | **FAIL** |
| ema9/21-adx30-long_short-futuresx1 | -2.07% | -10.85% | 20.11% | -0.287 | 1.094 | 39.39% | **FAIL** |
| ema9/21-adx30-long_short-futuresx2 | -4.24% | -21.14% | 35.07% | -0.355 | 1.079 | 36.36% | **FAIL** |
| ema9/21-adx30-long_short-futuresx3 | -7.69% | -30.77% | 47.42% | -0.420 | 1.065 | 36.36% | **FAIL** |
| ema9/21-adx30-long_short-futuresx5 | -13.63% | -47.86% | 65.85% | -0.544 | 1.040 | 36.36% | **FAIL** |
| ema12/26-adx20-long_only-spot | -2.34% | -10.81% | 15.10% | 0.366 | 1.263 | 48.48% | **FAIL** |
| ema12/26-adx20-long_only-futuresx1 | -2.36% | -11.02% | 15.17% | 0.274 | 1.263 | 48.48% | **FAIL** |
| ema12/26-adx20-long_only-futuresx2 | -5.49% | -20.99% | 28.49% | 0.217 | 1.243 | 48.48% | **FAIL** |
| ema12/26-adx20-long_only-futuresx3 | -8.59% | -29.99% | 40.12% | 0.158 | 1.224 | 45.45% | **FAIL** |
| ema12/26-adx20-long_only-futuresx5 | -15.24% | -45.39% | 58.98% | 0.035 | 1.188 | 45.45% | **FAIL** |
| ema12/26-adx20-long_short-spot | -2.34% | -10.81% | 15.10% | 0.366 | 1.263 | 48.48% | **FAIL** |
| ema12/26-adx20-long_short-futuresx1 | -2.69% | -18.15% | 25.16% | -0.557 | 1.043 | 39.39% | **FAIL** |
| ema12/26-adx20-long_short-futuresx2 | -6.95% | -33.94% | 44.38% | -0.643 | 1.030 | 36.36% | **FAIL** |
| ema12/26-adx20-long_short-futuresx3 | -12.69% | -47.45% | 58.99% | -0.727 | 1.018 | 33.33% | **FAIL** |
| ema12/26-adx20-long_short-futuresx5 | -24.59% | -68.23% | 78.29% | -0.892 | 0.998 | 33.33% | **FAIL** |
| ema12/26-adx25-long_only-spot | -2.51% | -7.72% | 12.84% | -0.119 | 1.108 | 33.33% | **FAIL** |
| ema12/26-adx25-long_only-futuresx1 | -2.77% | -7.73% | 12.85% | -0.199 | 1.108 | 33.33% | **FAIL** |
| ema12/26-adx25-long_only-futuresx2 | -5.60% | -15.32% | 24.34% | -0.246 | 1.094 | 33.33% | **FAIL** |
| ema12/26-adx25-long_only-futuresx3 | -8.49% | -22.70% | 34.59% | -0.294 | 1.079 | 33.33% | **FAIL** |
| ema12/26-adx25-long_only-futuresx5 | -14.39% | -36.67% | 51.83% | -0.400 | 1.051 | 33.33% | **FAIL** |
| ema12/26-adx25-long_short-spot | -2.51% | -7.72% | 12.84% | -0.119 | 1.108 | 33.33% | **FAIL** |
| ema12/26-adx25-long_short-futuresx1 | -3.02% | -13.91% | 18.70% | -0.444 | 1.057 | 42.42% | **FAIL** |
| ema12/26-adx25-long_short-futuresx2 | -6.21% | -26.87% | 34.21% | -0.536 | 1.041 | 39.39% | **FAIL** |
| ema12/26-adx25-long_short-futuresx3 | -9.54% | -38.78% | 47.04% | -0.628 | 1.027 | 39.39% | **FAIL** |
| ema12/26-adx25-long_short-futuresx5 | -16.55% | -59.15% | 66.28% | -0.816 | 1.001 | 33.33% | **FAIL** |
| ema12/26-adx30-long_only-spot | -1.24% | -9.54% | 12.88% | 0.280 | 1.279 | 36.36% | **FAIL** |
| ema12/26-adx30-long_only-futuresx1 | -1.26% | -9.56% | 12.89% | 0.223 | 1.279 | 36.36% | **FAIL** |
| ema12/26-adx30-long_only-futuresx2 | -2.51% | -18.70% | 24.51% | 0.201 | 1.267 | 36.36% | **FAIL** |
| ema12/26-adx30-long_only-futuresx3 | -3.76% | -27.41% | 34.96% | 0.179 | 1.255 | 36.36% | **FAIL** |
| ema12/26-adx30-long_only-futuresx5 | -6.37% | -43.50% | 52.73% | 0.133 | 1.231 | 36.36% | **FAIL** |
| ema12/26-adx30-long_short-spot | -1.24% | -9.54% | 12.88% | 0.280 | 1.279 | 36.36% | **FAIL** |
| ema12/26-adx30-long_short-futuresx1 | -2.79% | -12.83% | 21.83% | -0.273 | 1.073 | 45.45% | **FAIL** |
| ema12/26-adx30-long_short-futuresx2 | -5.70% | -24.50% | 38.93% | -0.330 | 1.060 | 45.45% | **FAIL** |
| ema12/26-adx30-long_short-futuresx3 | -8.73% | -35.07% | 52.41% | -0.386 | 1.048 | 39.39% | **FAIL** |
| ema12/26-adx30-long_short-futuresx5 | -15.07% | -53.12% | 71.47% | -0.498 | 1.025 | 36.36% | **FAIL** |
| ema20/50-adx20-long_only-spot | -0.44% | -8.43% | 14.65% | 0.891 | 1.510 | 48.48% | **FAIL** |
| ema20/50-adx20-long_only-futuresx1 | -0.55% | -8.43% | 14.64% | 0.815 | 1.510 | 42.42% | **FAIL** |
| ema20/50-adx20-long_only-futuresx2 | -1.32% | -16.46% | 27.09% | 0.775 | 1.488 | 42.42% | **FAIL** |
| ema20/50-adx20-long_only-futuresx3 | -2.29% | -24.08% | 37.74% | 0.735 | 1.467 | 42.42% | **FAIL** |
| ema20/50-adx20-long_only-futuresx5 | -4.81% | -38.14% | 54.80% | 0.656 | 1.428 | 39.39% | **FAIL** |
| ema20/50-adx20-long_short-spot | -0.44% | -8.43% | 14.65% | 0.891 | 1.510 | 48.48% | **FAIL** |
| ema20/50-adx20-long_short-futuresx1 | 1.32% | -19.78% | 24.42% | 0.191 | 1.177 | 51.52% | **FAIL** |
| ema20/50-adx20-long_short-futuresx2 | 2.15% | -37.00% | 42.14% | 0.116 | 1.159 | 51.52% | **FAIL** |
| ema20/50-adx20-long_short-futuresx3 | 2.17% | -51.67% | 55.55% | 0.039 | 1.142 | 51.52% | **FAIL** |
| ema20/50-adx20-long_short-futuresx5 | -0.86% | -73.74% | 76.34% | -0.119 | 1.112 | 48.48% | **FAIL** |
| ema20/50-adx25-long_only-spot | -1.74% | -8.04% | 11.87% | 0.173 | 1.203 | 42.42% | **FAIL** |
| ema20/50-adx25-long_only-futuresx1 | -2.04% | -8.24% | 11.87% | 0.102 | 1.203 | 42.42% | **FAIL** |
| ema20/50-adx25-long_only-futuresx2 | -4.30% | -16.56% | 22.38% | 0.071 | 1.190 | 39.39% | **FAIL** |
| ema20/50-adx25-long_only-futuresx3 | -6.79% | -24.89% | 31.68% | 0.040 | 1.177 | 39.39% | **FAIL** |
| ema20/50-adx25-long_only-futuresx5 | -12.38% | -41.18% | 47.26% | -0.025 | 1.152 | 39.39% | **FAIL** |
| ema20/50-adx25-long_short-spot | -1.74% | -8.04% | 11.87% | 0.173 | 1.203 | 42.42% | **FAIL** |
| ema20/50-adx25-long_short-futuresx1 | -3.14% | -19.89% | 22.69% | -0.178 | 1.099 | 45.45% | **FAIL** |
| ema20/50-adx25-long_short-futuresx2 | -6.85% | -37.01% | 41.36% | -0.261 | 1.083 | 45.45% | **FAIL** |
| ema20/50-adx25-long_short-futuresx3 | -10.69% | -51.47% | 56.44% | -0.352 | 1.067 | 45.45% | **FAIL** |
| ema20/50-adx25-long_short-futuresx5 | -18.40% | -73.21% | 77.67% | -0.561 | 1.035 | 42.42% | **FAIL** |
| ema20/50-adx30-long_only-spot | -1.24% | -9.58% | 13.63% | 0.376 | 1.330 | 42.42% | **FAIL** |
| ema20/50-adx30-long_only-futuresx1 | -1.25% | -9.59% | 13.64% | 0.322 | 1.330 | 42.42% | **FAIL** |
| ema20/50-adx30-long_only-futuresx2 | -2.53% | -18.89% | 25.92% | 0.306 | 1.319 | 42.42% | **FAIL** |
| ema20/50-adx30-long_only-futuresx3 | -3.96% | -27.86% | 36.96% | 0.289 | 1.309 | 42.42% | **FAIL** |
| ema20/50-adx30-long_only-futuresx5 | -7.13% | -44.75% | 55.68% | 0.253 | 1.288 | 42.42% | **FAIL** |
| ema20/50-adx30-long_short-spot | -1.24% | -9.58% | 13.63% | 0.376 | 1.330 | 42.42% | **FAIL** |
| ema20/50-adx30-long_short-futuresx1 | -3.22% | -12.41% | 22.47% | -0.369 | 1.043 | 42.42% | **FAIL** |
| ema20/50-adx30-long_short-futuresx2 | -6.44% | -23.72% | 39.97% | -0.431 | 1.030 | 42.42% | **FAIL** |
| ema20/50-adx30-long_short-futuresx3 | -9.64% | -34.00% | 53.74% | -0.496 | 1.017 | 42.42% | **FAIL** |
| ema20/50-adx30-long_short-futuresx5 | -16.00% | -51.64% | 73.28% | -0.632 | 0.993 | 42.42% | **FAIL** |

## Significance (window returns as samples)

Deflated Sharpe corrects for 81 OOS-compared trial(s) (grid of 90). Samples: every 1. window (non-overlapping). Significance gate: max p off, min deflated Sharpe P off. Few windows give wide intervals; treat a non-significant result as unproven, not as zero edge.

p (t) is corrected for lag-1 autocorrelation between windows; p (iid) is not.

| Variant | t | p (t) | p (iid) | p (bootstrap) | Sharpe 95% CI | Win rate 95% CI | Deflated Sharpe P |
|---|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 1.10 | 0.278 | 0.278 | 0.239 | -0.44 .. 1.78 | 41%..73% | - |
| ema9/21-adx20-long_only-spot | 0.26 | 0.798 | 0.798 | 0.814 | -1.03 .. 1.35 | 30%..62% | 0.043 |
| ema9/21-adx20-long_only-futuresx1 | 0.10 | 0.923 | 0.923 | 0.925 | -1.14 .. 1.26 | 30%..62% | 0.031 |
| ema9/21-adx20-long_only-futuresx2 | 0.02 | 0.986 | 0.986 | 0.984 | -1.20 .. 1.22 | 30%..62% | 0.027 |
| ema9/21-adx20-long_only-futuresx3 | -0.06 | 0.949 | 0.949 | 0.950 | -1.25 .. 1.18 | 30%..62% | 0.023 |
| ema9/21-adx20-long_only-futuresx5 | -0.24 | 0.815 | 0.815 | 0.821 | -1.37 .. 1.09 | 30%..62% | 0.016 |
| ema9/21-adx20-long_short-spot | 0.26 | 0.798 | 0.798 | 0.814 | -1.03 .. 1.35 | 30%..62% | 0.043 |
| ema9/21-adx20-long_short-futuresx1 | -1.55 | 0.132 | 0.132 | 0.114 | -2.25 .. 0.38 | 22%..53% | 0.001 |
| ema9/21-adx20-long_short-futuresx2 | -1.67 | 0.105 | 0.105 | 0.088 | -2.37 .. 0.34 | 20%..50% | 0.001 |
| ema9/21-adx20-long_short-futuresx3 | -1.78 | 0.085 | 0.085 | 0.071 | -2.48 .. 0.32 | 17%..47% | 0.001 |
| ema9/21-adx20-long_short-futuresx5 | -1.97 | 0.057 | 0.057 | 0.050 | -2.68 .. 0.28 | 15%..44% | 0.001 |
| ema9/21-adx25-long_only-spot | -0.62 | 0.542 | 0.542 | 0.534 | -1.64 .. 0.89 | 22%..53% | 0.008 |
| ema9/21-adx25-long_only-futuresx1 | -0.75 | 0.459 | 0.459 | 0.450 | -1.74 .. 0.83 | 20%..50% | 0.006 |
| ema9/21-adx25-long_only-futuresx2 | -0.80 | 0.431 | 0.431 | 0.419 | -1.78 .. 0.81 | 20%..50% | 0.006 |
| ema9/21-adx25-long_only-futuresx3 | -0.85 | 0.401 | 0.401 | 0.388 | -1.83 .. 0.80 | 20%..50% | 0.005 |
| ema9/21-adx25-long_only-futuresx5 | -0.97 | 0.338 | 0.338 | 0.321 | -1.95 .. 0.77 | 20%..50% | 0.005 |
| ema9/21-adx25-long_short-spot | -0.62 | 0.542 | 0.542 | 0.534 | -1.64 .. 0.89 | 22%..53% | 0.008 |
| ema9/21-adx25-long_short-futuresx1 | -1.56 | 0.127 | 0.127 | 0.117 | -2.23 .. 0.33 | 20%..50% | 0.000 |
| ema9/21-adx25-long_short-futuresx2 | -1.72 | 0.096 | 0.096 | 0.087 | -2.35 .. 0.27 | 17%..47% | 0.000 |
| ema9/21-adx25-long_short-futuresx3 | -1.86 | 0.072 | 0.072 | 0.066 | -2.48 .. 0.22 | 17%..47% | 0.000 |
| ema9/21-adx25-long_short-futuresx5 | -2.13 | 0.041 | 0.041 | 0.034 | -2.74 .. 0.15 | 13%..41% | 0.000 |
| ema9/21-adx30-long_only-spot | 0.47 | 0.641 | 0.641 | 0.652 | -0.87 .. 1.44 | 25%..56% | 0.061 |
| ema9/21-adx30-long_only-futuresx1 | 0.37 | 0.712 | 0.712 | 0.726 | -0.94 .. 1.39 | 25%..56% | 0.051 |
| ema9/21-adx30-long_only-futuresx2 | 0.34 | 0.739 | 0.739 | 0.755 | -0.96 .. 1.37 | 25%..56% | 0.048 |
| ema9/21-adx30-long_only-futuresx3 | 0.30 | 0.767 | 0.767 | 0.784 | -0.99 .. 1.35 | 25%..56% | 0.044 |
| ema9/21-adx30-long_only-futuresx5 | 0.22 | 0.828 | 0.828 | 0.848 | -1.04 .. 1.31 | 25%..56% | 0.038 |
| ema9/21-adx30-long_short-spot | 0.47 | 0.641 | 0.641 | 0.652 | -0.87 .. 1.44 | 25%..56% | 0.061 |
| ema9/21-adx30-long_short-futuresx1 | -0.47 | 0.639 | 0.639 | 0.646 | -1.53 .. 0.96 | 25%..56% | 0.010 |
| ema9/21-adx30-long_short-futuresx2 | -0.59 | 0.562 | 0.562 | 0.564 | -1.62 .. 0.90 | 22%..53% | 0.008 |
| ema9/21-adx30-long_short-futuresx3 | -0.69 | 0.494 | 0.494 | 0.497 | -1.70 .. 0.86 | 22%..53% | 0.006 |
| ema9/21-adx30-long_short-futuresx5 | -0.90 | 0.377 | 0.377 | 0.382 | -1.86 .. 0.77 | 22%..53% | 0.005 |
| ema12/26-adx20-long_only-spot | 0.60 | 0.551 | 0.551 | 0.544 | -0.78 .. 1.51 | 33%..65% | 0.077 |
| ema12/26-adx20-long_only-futuresx1 | 0.45 | 0.655 | 0.655 | 0.655 | -0.88 .. 1.43 | 33%..65% | 0.059 |
| ema12/26-adx20-long_only-futuresx2 | 0.36 | 0.724 | 0.724 | 0.724 | -0.95 .. 1.38 | 33%..65% | 0.050 |
| ema12/26-adx20-long_only-futuresx3 | 0.26 | 0.797 | 0.797 | 0.807 | -1.02 .. 1.34 | 30%..62% | 0.042 |
| ema12/26-adx20-long_only-futuresx5 | 0.06 | 0.954 | 0.954 | 0.950 | -1.17 .. 1.24 | 30%..62% | 0.029 |
| ema12/26-adx20-long_short-spot | 0.60 | 0.551 | 0.551 | 0.544 | -0.78 .. 1.51 | 33%..65% | 0.077 |
| ema12/26-adx20-long_short-futuresx1 | -0.92 | 0.366 | 0.366 | 0.356 | -1.82 .. 0.70 | 25%..56% | 0.003 |
| ema12/26-adx20-long_short-futuresx2 | -1.06 | 0.298 | 0.298 | 0.284 | -1.92 .. 0.64 | 22%..53% | 0.002 |
| ema12/26-adx20-long_short-futuresx3 | -1.20 | 0.240 | 0.240 | 0.220 | -2.03 .. 0.58 | 20%..50% | 0.002 |
| ema12/26-adx20-long_short-futuresx5 | -1.47 | 0.152 | 0.152 | 0.132 | -2.25 .. 0.47 | 20%..50% | 0.001 |
| ema12/26-adx25-long_only-spot | -0.20 | 0.846 | 0.846 | 0.845 | -1.36 .. 1.12 | 20%..50% | 0.019 |
| ema12/26-adx25-long_only-futuresx1 | -0.33 | 0.745 | 0.745 | 0.742 | -1.46 .. 1.06 | 20%..50% | 0.015 |
| ema12/26-adx25-long_only-futuresx2 | -0.40 | 0.688 | 0.688 | 0.677 | -1.52 .. 1.03 | 20%..50% | 0.013 |
| ema12/26-adx25-long_only-futuresx3 | -0.48 | 0.631 | 0.631 | 0.623 | -1.58 .. 1.00 | 20%..50% | 0.012 |
| ema12/26-adx25-long_only-futuresx5 | -0.66 | 0.515 | 0.515 | 0.508 | -1.72 .. 0.92 | 20%..50% | 0.009 |
| ema12/26-adx25-long_short-spot | -0.20 | 0.846 | 0.846 | 0.845 | -1.36 .. 1.12 | 20%..50% | 0.019 |
| ema12/26-adx25-long_short-futuresx1 | -0.73 | 0.470 | 0.470 | 0.457 | -1.69 .. 0.80 | 27%..59% | 0.005 |
| ema12/26-adx25-long_short-futuresx2 | -0.88 | 0.384 | 0.384 | 0.372 | -1.80 .. 0.73 | 25%..56% | 0.004 |
| ema12/26-adx25-long_short-futuresx3 | -1.03 | 0.308 | 0.308 | 0.299 | -1.91 .. 0.66 | 25%..56% | 0.003 |
| ema12/26-adx25-long_short-futuresx5 | -1.34 | 0.188 | 0.188 | 0.175 | -2.16 .. 0.53 | 20%..50% | 0.002 |
| ema12/26-adx30-long_only-spot | 0.46 | 0.648 | 0.648 | 0.660 | -0.87 .. 1.43 | 22%..53% | 0.058 |
| ema12/26-adx30-long_only-futuresx1 | 0.37 | 0.715 | 0.715 | 0.724 | -0.94 .. 1.38 | 22%..53% | 0.050 |
| ema12/26-adx30-long_only-futuresx2 | 0.33 | 0.742 | 0.742 | 0.747 | -0.96 .. 1.37 | 22%..53% | 0.046 |
| ema12/26-adx30-long_only-futuresx3 | 0.29 | 0.770 | 0.770 | 0.778 | -0.99 .. 1.35 | 22%..53% | 0.043 |
| ema12/26-adx30-long_only-futuresx5 | 0.22 | 0.828 | 0.828 | 0.833 | -1.04 .. 1.31 | 22%..53% | 0.038 |
| ema12/26-adx30-long_short-spot | 0.46 | 0.648 | 0.648 | 0.660 | -0.87 .. 1.43 | 22%..53% | 0.058 |
| ema12/26-adx30-long_short-futuresx1 | -0.45 | 0.656 | 0.656 | 0.649 | -1.50 .. 0.96 | 30%..62% | 0.010 |
| ema12/26-adx30-long_short-futuresx2 | -0.54 | 0.591 | 0.591 | 0.577 | -1.57 .. 0.91 | 30%..62% | 0.008 |
| ema12/26-adx30-long_short-futuresx3 | -0.64 | 0.530 | 0.530 | 0.522 | -1.63 .. 0.86 | 25%..56% | 0.006 |
| ema12/26-adx30-long_short-futuresx5 | -0.82 | 0.419 | 0.419 | 0.406 | -1.77 .. 0.77 | 22%..53% | 0.004 |
| ema20/50-adx20-long_only-spot | 1.47 | 0.152 | 0.152 | 0.124 | -0.12 .. 1.90 | 33%..65% | 0.275 |
| ema20/50-adx20-long_only-futuresx1 | 1.34 | 0.189 | 0.189 | 0.164 | -0.21 .. 1.84 | 27%..59% | 0.231 |
| ema20/50-adx20-long_only-futuresx2 | 1.28 | 0.211 | 0.211 | 0.184 | -0.24 .. 1.80 | 27%..59% | 0.208 |
| ema20/50-adx20-long_only-futuresx3 | 1.21 | 0.235 | 0.235 | 0.213 | -0.28 .. 1.75 | 27%..59% | 0.186 |
| ema20/50-adx20-long_only-futuresx5 | 1.08 | 0.288 | 0.288 | 0.270 | -0.36 .. 1.67 | 25%..56% | 0.147 |
| ema20/50-adx20-long_short-spot | 1.47 | 0.152 | 0.152 | 0.124 | -0.12 .. 1.90 | 33%..65% | 0.275 |
| ema20/50-adx20-long_short-futuresx1 | 0.31 | 0.758 | 0.755 | 0.743 | -1.01 .. 1.40 | 35%..67% | 0.051 |
| ema20/50-adx20-long_short-futuresx2 | 0.19 | 0.850 | 0.850 | 0.842 | -1.09 .. 1.32 | 35%..67% | 0.039 |
| ema20/50-adx20-long_short-futuresx3 | 0.06 | 0.949 | 0.949 | 0.947 | -1.17 .. 1.24 | 35%..67% | 0.030 |
| ema20/50-adx20-long_short-futuresx5 | -0.20 | 0.846 | 0.846 | 0.846 | -1.34 .. 1.10 | 33%..65% | 0.017 |
| ema20/50-adx25-long_only-spot | 0.27 | 0.785 | 0.778 | 0.765 | -0.99 .. 1.34 | 27%..59% | 0.042 |
| ema20/50-adx25-long_only-futuresx1 | 0.16 | 0.870 | 0.867 | 0.847 | -1.08 .. 1.28 | 27%..59% | 0.034 |
| ema20/50-adx25-long_only-futuresx2 | 0.11 | 0.910 | 0.907 | 0.896 | -1.12 .. 1.26 | 25%..56% | 0.031 |
| ema20/50-adx25-long_only-futuresx3 | 0.06 | 0.950 | 0.948 | 0.939 | -1.16 .. 1.24 | 25%..56% | 0.029 |
| ema20/50-adx25-long_only-futuresx5 | -0.04 | 0.969 | 0.967 | 0.964 | -1.24 .. 1.19 | 25%..56% | 0.024 |
| ema20/50-adx25-long_short-spot | 0.27 | 0.785 | 0.778 | 0.765 | -0.99 .. 1.34 | 27%..59% | 0.042 |
| ema20/50-adx25-long_short-futuresx1 | -0.29 | 0.773 | 0.772 | 0.769 | -1.39 .. 1.04 | 30%..62% | 0.013 |
| ema20/50-adx25-long_short-futuresx2 | -0.43 | 0.672 | 0.671 | 0.657 | -1.48 .. 0.96 | 30%..62% | 0.010 |
| ema20/50-adx25-long_short-futuresx3 | -0.58 | 0.568 | 0.567 | 0.547 | -1.58 .. 0.88 | 30%..62% | 0.007 |
| ema20/50-adx25-long_short-futuresx5 | -0.92 | 0.363 | 0.363 | 0.339 | -1.82 .. 0.70 | 27%..59% | 0.003 |
| ema20/50-adx30-long_only-spot | 0.62 | 0.541 | 0.541 | 0.545 | -0.75 .. 1.50 | 27%..59% | 0.076 |
| ema20/50-adx30-long_only-futuresx1 | 0.53 | 0.599 | 0.599 | 0.595 | -0.81 .. 1.46 | 27%..59% | 0.065 |
| ema20/50-adx30-long_only-futuresx2 | 0.50 | 0.618 | 0.618 | 0.615 | -0.83 .. 1.44 | 27%..59% | 0.062 |
| ema20/50-adx30-long_only-futuresx3 | 0.48 | 0.637 | 0.637 | 0.640 | -0.85 .. 1.43 | 27%..59% | 0.059 |
| ema20/50-adx30-long_only-futuresx5 | 0.42 | 0.680 | 0.680 | 0.688 | -0.89 .. 1.39 | 27%..59% | 0.052 |
| ema20/50-adx30-long_short-spot | 0.62 | 0.541 | 0.541 | 0.545 | -0.75 .. 1.50 | 27%..59% | 0.076 |
| ema20/50-adx30-long_short-futuresx1 | -0.61 | 0.548 | 0.548 | 0.534 | -1.61 .. 0.88 | 27%..59% | 0.007 |
| ema20/50-adx30-long_short-futuresx2 | -0.71 | 0.483 | 0.483 | 0.478 | -1.69 .. 0.82 | 27%..59% | 0.005 |
| ema20/50-adx30-long_short-futuresx3 | -0.82 | 0.420 | 0.420 | 0.413 | -1.76 .. 0.77 | 27%..59% | 0.004 |
| ema20/50-adx30-long_short-futuresx5 | -1.04 | 0.306 | 0.306 | 0.298 | -1.92 .. 0.66 | 27%..59% | 0.003 |

## Monte Carlo drawdown (trade-order bootstrap, 1000 paths)

| Variant | Trades | Observed DD | DD p50 | DD p95 | DD p99 | P(DD > limit) | Final return p5..p95 |
|---|---|---|---|---|---|---|---|
| ema9/21-adx20-long_only-spot | 433 | 40.45% | 40.91% | 63.52% | 70.32% | 93.7% (limit 25%) | -54.40%..121.69% |
| ema9/21-adx20-long_only-futuresx1 | 433 | 41.48% | 42.38% | 65.10% | 71.75% | 94.6% (limit 25%) | -57.11%..105.19% |
| ema9/21-adx20-long_only-futuresx2 | 433 | 67.95% | 70.29% | 89.69% | 93.30% | 100.0% (limit 25%) | -85.47%..211.27% |
| ema9/21-adx20-long_only-futuresx3 | 433 | 84.19% | 86.77% | 97.36% | 98.67% | 100.0% (limit 25%) | -95.90%..243.65% |
| ema9/21-adx20-long_only-futuresx5 | 433 | 97.97% | 98.37% | 99.90% | 99.97% | 100.0% (limit 25%) | -99.82%..83.56% |
| ema9/21-adx20-long_short-spot | 433 | 40.45% | 40.91% | 63.52% | 70.32% | 93.7% (limit 25%) | -54.40%..121.69% |
| ema9/21-adx20-long_short-futuresx1 | 867 | 67.22% | 73.82% | 88.87% | 93.07% | 99.9% (limit 25%) | -87.24%..-3.09% |
| ema9/21-adx20-long_short-futuresx2 | 867 | 92.66% | 95.20% | 99.15% | 99.64% | 100.0% (limit 25%) | -98.90%..-44.71% |
| ema9/21-adx20-long_short-futuresx3 | 867 | 98.89% | 99.39% | 99.95% | 99.99% | 100.0% (limit 25%) | -99.94%..-78.93% |
| ema9/21-adx20-long_short-futuresx5 | 867 | 99.99% | 100.00% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-98.93% |
| ema9/21-adx25-long_only-spot | 355 | 48.05% | 46.80% | 69.12% | 75.00% | 96.4% (limit 25%) | -64.89%..41.36% |
| ema9/21-adx25-long_only-futuresx1 | 355 | 49.30% | 48.33% | 70.15% | 75.93% | 96.9% (limit 25%) | -66.25%..32.92% |
| ema9/21-adx25-long_only-futuresx2 | 355 | 76.16% | 75.55% | 92.16% | 94.85% | 100.0% (limit 25%) | -90.10%..39.32% |
| ema9/21-adx25-long_only-futuresx3 | 355 | 90.42% | 89.90% | 98.21% | 99.07% | 100.0% (limit 25%) | -97.45%..23.45% |
| ema9/21-adx25-long_only-futuresx5 | 355 | 99.04% | 98.86% | 99.94% | 99.98% | 100.0% (limit 25%) | -99.91%..-43.86% |
| ema9/21-adx25-long_short-spot | 355 | 48.05% | 46.80% | 69.12% | 75.00% | 96.4% (limit 25%) | -64.89%..41.36% |
| ema9/21-adx25-long_short-futuresx1 | 667 | 64.40% | 68.37% | 85.14% | 89.65% | 100.0% (limit 25%) | -83.35%..9.17% |
| ema9/21-adx25-long_short-futuresx2 | 667 | 90.69% | 92.33% | 98.30% | 99.17% | 100.0% (limit 25%) | -97.85%..-22.32% |
| ema9/21-adx25-long_short-futuresx3 | 667 | 98.12% | 98.52% | 99.84% | 99.94% | 100.0% (limit 25%) | -99.79%..-61.08% |
| ema9/21-adx25-long_short-futuresx5 | 667 | 99.96% | 99.97% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-95.83% |
| ema9/21-adx30-long_only-spot | 240 | 28.59% | 28.10% | 48.66% | 56.51% | 63.1% (limit 25%) | -37.92%..110.29% |
| ema9/21-adx30-long_only-futuresx1 | 240 | 29.45% | 29.15% | 49.63% | 57.31% | 66.8% (limit 25%) | -39.85%..102.72% |
| ema9/21-adx30-long_only-futuresx2 | 240 | 52.21% | 52.20% | 76.58% | 83.55% | 99.1% (limit 25%) | -69.10%..230.47% |
| ema9/21-adx30-long_only-futuresx3 | 240 | 68.83% | 69.36% | 90.37% | 94.35% | 100.0% (limit 25%) | -85.94%..355.25% |
| ema9/21-adx30-long_only-futuresx5 | 240 | 90.31% | 90.19% | 98.76% | 99.57% | 100.0% (limit 25%) | -98.04%..410.27% |
| ema9/21-adx30-long_short-spot | 240 | 28.59% | 28.10% | 48.66% | 56.51% | 63.1% (limit 25%) | -37.92%..110.29% |
| ema9/21-adx30-long_short-futuresx1 | 454 | 39.85% | 49.73% | 73.19% | 78.10% | 97.6% (limit 25%) | -68.36%..69.12% |
| ema9/21-adx30-long_short-futuresx2 | 454 | 70.53% | 78.74% | 94.18% | 96.19% | 100.0% (limit 25%) | -92.24%..99.66% |
| ema9/21-adx30-long_short-futuresx3 | 454 | 88.29% | 92.47% | 98.96% | 99.47% | 100.0% (limit 25%) | -98.40%..70.95% |
| ema9/21-adx30-long_short-futuresx5 | 454 | 99.12% | 99.48% | 99.98% | 99.99% | 100.0% (limit 25%) | -99.97%..-45.01% |
| ema12/26-adx20-long_only-spot | 364 | 40.11% | 37.50% | 59.12% | 68.15% | 89.2% (limit 25%) | -44.25%..181.44% |
| ema12/26-adx20-long_only-futuresx1 | 364 | 40.95% | 39.03% | 60.74% | 69.48% | 91.3% (limit 25%) | -47.65%..161.10% |
| ema12/26-adx20-long_only-futuresx2 | 364 | 68.26% | 66.50% | 86.70% | 92.15% | 100.0% (limit 25%) | -79.31%..348.38% |
| ema12/26-adx20-long_only-futuresx3 | 364 | 84.80% | 83.75% | 96.36% | 98.35% | 100.0% (limit 25%) | -93.63%..479.89% |
| ema12/26-adx20-long_only-futuresx5 | 364 | 98.01% | 97.75% | 99.85% | 99.96% | 100.0% (limit 25%) | -99.70%..290.33% |
| ema12/26-adx20-long_short-spot | 364 | 40.11% | 37.50% | 59.12% | 68.15% | 89.2% (limit 25%) | -44.25%..181.44% |
| ema12/26-adx20-long_short-futuresx1 | 722 | 65.65% | 68.76% | 86.21% | 90.29% | 100.0% (limit 25%) | -82.68%..37.65% |
| ema12/26-adx20-long_short-futuresx2 | 722 | 90.85% | 93.04% | 98.71% | 99.32% | 100.0% (limit 25%) | -98.13%..3.94% |
| ema12/26-adx20-long_short-futuresx3 | 722 | 98.06% | 98.91% | 99.92% | 99.97% | 100.0% (limit 25%) | -99.87%..-53.46% |
| ema12/26-adx20-long_short-futuresx5 | 722 | 99.98% | 99.99% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-97.58% |
| ema12/26-adx25-long_only-spot | 304 | 48.38% | 42.77% | 64.63% | 71.26% | 93.2% (limit 25%) | -59.08%..71.93% |
| ema12/26-adx25-long_only-futuresx1 | 304 | 49.28% | 43.94% | 65.73% | 72.06% | 94.2% (limit 25%) | -60.59%..64.06% |
| ema12/26-adx25-long_only-futuresx2 | 304 | 76.43% | 72.29% | 89.95% | 93.25% | 100.0% (limit 25%) | -87.51%..100.68% |
| ema12/26-adx25-long_only-futuresx3 | 304 | 90.04% | 88.20% | 97.57% | 98.67% | 100.0% (limit 25%) | -96.84%..93.70% |
| ema12/26-adx25-long_only-futuresx5 | 304 | 99.03% | 98.80% | 99.94% | 99.98% | 100.0% (limit 25%) | -99.91%..-12.64% |
| ema12/26-adx25-long_short-spot | 304 | 48.38% | 42.77% | 64.63% | 71.26% | 93.2% (limit 25%) | -59.08%..71.93% |
| ema12/26-adx25-long_short-futuresx1 | 562 | 55.35% | 59.78% | 79.80% | 85.98% | 99.8% (limit 25%) | -75.84%..51.88% |
| ema12/26-adx25-long_short-futuresx2 | 562 | 84.20% | 87.62% | 96.92% | 98.57% | 100.0% (limit 25%) | -96.17%..46.69% |
| ema12/26-adx25-long_short-futuresx3 | 562 | 95.50% | 97.16% | 99.69% | 99.89% | 100.0% (limit 25%) | -99.57%..-12.91% |
| ema12/26-adx25-long_short-futuresx5 | 562 | 99.88% | 99.95% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-90.37% |
| ema12/26-adx30-long_only-spot | 206 | 33.52% | 29.62% | 49.56% | 56.21% | 67.4% (limit 25%) | -41.48%..119.61% |
| ema12/26-adx30-long_only-futuresx1 | 206 | 34.29% | 30.53% | 50.81% | 57.62% | 69.1% (limit 25%) | -43.32%..111.21% |
| ema12/26-adx30-long_only-futuresx2 | 206 | 58.74% | 54.36% | 78.38% | 84.46% | 99.1% (limit 25%) | -72.00%..266.94% |
| ema12/26-adx30-long_only-futuresx3 | 206 | 75.21% | 72.13% | 91.41% | 94.90% | 100.0% (limit 25%) | -87.85%..440.60% |
| ema12/26-adx30-long_only-futuresx5 | 206 | 92.95% | 92.01% | 99.05% | 99.62% | 100.0% (limit 25%) | -98.49%..608.35% |
| ema12/26-adx30-long_short-spot | 206 | 33.52% | 29.62% | 49.56% | 56.21% | 67.4% (limit 25%) | -41.48%..119.61% |
| ema12/26-adx30-long_short-futuresx1 | 394 | 46.14% | 50.23% | 72.86% | 79.12% | 98.2% (limit 25%) | -67.74%..63.09% |
| ema12/26-adx30-long_short-futuresx2 | 394 | 75.91% | 79.00% | 93.96% | 96.25% | 100.0% (limit 25%) | -91.96%..91.42% |
| ema12/26-adx30-long_short-futuresx3 | 394 | 90.89% | 92.64% | 98.95% | 99.48% | 100.0% (limit 25%) | -98.50%..55.36% |
| ema12/26-adx30-long_short-futuresx5 | 394 | 99.23% | 99.57% | 99.99% | 100.00% | 100.0% (limit 25%) | -99.98%..-56.50% |
| ema20/50-adx20-long_only-spot | 298 | 27.04% | 27.08% | 45.43% | 52.57% | 59.1% (limit 25%) | -19.25%..321.89% |
| ema20/50-adx20-long_only-futuresx1 | 298 | 28.71% | 28.02% | 46.68% | 53.98% | 63.9% (limit 25%) | -23.88%..290.02% |
| ema20/50-adx20-long_only-futuresx2 | 298 | 54.41% | 51.25% | 75.05% | 82.53% | 99.9% (limit 25%) | -54.39%..983.04% |
| ema20/50-adx20-long_only-futuresx3 | 298 | 73.81% | 69.71% | 90.22% | 94.59% | 100.0% (limit 25%) | -78.72%..2005.95% |
| ema20/50-adx20-long_only-futuresx5 | 298 | 93.79% | 91.74% | 99.20% | 99.71% | 100.0% (limit 25%) | -97.91%..3147.37% |
| ema20/50-adx20-long_short-spot | 298 | 27.04% | 27.08% | 45.43% | 52.57% | 59.1% (limit 25%) | -19.25%..321.89% |
| ema20/50-adx20-long_short-futuresx1 | 563 | 48.65% | 51.32% | 74.57% | 81.08% | 99.2% (limit 25%) | -67.13%..180.37% |
| ema20/50-adx20-long_short-futuresx2 | 563 | 78.13% | 81.09% | 95.58% | 97.82% | 100.0% (limit 25%) | -93.39%..320.82% |
| ema20/50-adx20-long_short-futuresx3 | 563 | 92.36% | 94.84% | 99.55% | 99.81% | 100.0% (limit 25%) | -99.21%..257.14% |
| ema20/50-adx20-long_short-futuresx5 | 563 | 99.68% | 99.90% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-31.44% |
| ema20/50-adx25-long_only-spot | 252 | 42.69% | 35.65% | 57.12% | 64.96% | 84.2% (limit 25%) | -48.18%..113.61% |
| ema20/50-adx25-long_only-futuresx1 | 252 | 43.58% | 36.78% | 58.51% | 66.27% | 85.8% (limit 25%) | -50.47%..102.21% |
| ema20/50-adx25-long_only-futuresx2 | 252 | 71.07% | 63.67% | 85.16% | 89.98% | 100.0% (limit 25%) | -79.47%..220.25% |
| ema20/50-adx25-long_only-futuresx3 | 252 | 86.58% | 81.24% | 95.58% | 97.41% | 100.0% (limit 25%) | -93.15%..296.32% |
| ema20/50-adx25-long_only-futuresx5 | 252 | 98.31% | 96.91% | 99.81% | 99.92% | 100.0% (limit 25%) | -99.68%..219.54% |
| ema20/50-adx25-long_short-spot | 252 | 42.69% | 35.65% | 57.12% | 64.96% | 84.2% (limit 25%) | -48.18%..113.61% |
| ema20/50-adx25-long_short-futuresx1 | 478 | 48.55% | 53.58% | 76.18% | 83.27% | 99.1% (limit 25%) | -70.37%..95.29% |
| ema20/50-adx25-long_short-futuresx2 | 478 | 77.91% | 83.00% | 95.82% | 97.84% | 100.0% (limit 25%) | -93.92%..135.29% |
| ema20/50-adx25-long_short-futuresx3 | 478 | 92.72% | 95.31% | 99.50% | 99.81% | 100.0% (limit 25%) | -99.18%..81.25% |
| ema20/50-adx25-long_short-futuresx5 | 478 | 99.82% | 99.90% | 100.00% | 100.00% | 100.0% (limit 25%) | -100.00%..-69.78% |
| ema20/50-adx30-long_only-spot | 183 | 34.96% | 26.79% | 46.78% | 54.51% | 57.5% (limit 25%) | -36.43%..120.91% |
| ema20/50-adx30-long_only-futuresx1 | 183 | 35.75% | 27.58% | 47.52% | 55.63% | 61.0% (limit 25%) | -38.27%..111.89% |
| ema20/50-adx30-long_only-futuresx2 | 183 | 60.74% | 50.34% | 74.48% | 82.44% | 98.8% (limit 25%) | -66.58%..273.38% |
| ema20/50-adx30-long_only-futuresx3 | 183 | 77.17% | 68.06% | 88.79% | 93.62% | 100.0% (limit 25%) | -83.61%..458.57% |
| ema20/50-adx30-long_only-futuresx5 | 183 | 93.39% | 89.32% | 98.48% | 99.37% | 100.0% (limit 25%) | -97.44%..656.90% |
| ema20/50-adx30-long_short-spot | 183 | 34.96% | 26.79% | 46.78% | 54.51% | 57.5% (limit 25%) | -36.43%..120.91% |
| ema20/50-adx30-long_short-futuresx1 | 363 | 53.91% | 52.11% | 72.06% | 77.92% | 97.4% (limit 25%) | -68.26%..60.71% |
| ema20/50-adx30-long_short-futuresx2 | 363 | 81.09% | 80.29% | 93.72% | 96.14% | 100.0% (limit 25%) | -92.22%..82.82% |
| ema20/50-adx30-long_short-futuresx3 | 363 | 93.04% | 93.50% | 98.89% | 99.49% | 100.0% (limit 25%) | -98.55%..54.26% |
| ema20/50-adx30-long_short-futuresx5 | 363 | 99.56% | 99.66% | 99.98% | 100.00% | 100.0% (limit 25%) | -99.98%..-55.88% |

## Gate failure reasons

- `ema9/21-adx20-long_only-spot`: median OOS return -2.27% does not beat spot baseline 1.66%
- `ema9/21-adx20-long_only-futuresx1`: median OOS return -2.62% does not beat spot baseline 1.66%
- `ema9/21-adx20-long_only-futuresx2`: median OOS return -5.38% does not beat spot baseline 1.66%; max drawdown 29.59% exceeds limit 25.00%
- `ema9/21-adx20-long_only-futuresx3`: median OOS return -8.26% does not beat spot baseline 1.66%; max drawdown 41.69% exceeds limit 25.00%; sharpe -0.039 below minimum 0.000
- `ema9/21-adx20-long_only-futuresx5`: median OOS return -14.28% does not beat spot baseline 1.66%; max drawdown 61.07% exceeds limit 25.00%; sharpe -0.143 below minimum 0.000
- `ema9/21-adx20-long_short-spot`: median OOS return -2.27% does not beat spot baseline 1.66%
- `ema9/21-adx20-long_short-futuresx1`: median OOS return -3.10% does not beat spot baseline 1.66%; max drawdown 25.11% exceeds limit 25.00%; sharpe -0.939 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema9/21-adx20-long_short-futuresx2`: median OOS return -7.11% does not beat spot baseline 1.66%; max drawdown 44.27% exceeds limit 25.00%; sharpe -1.013 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx20-long_short-futuresx3`: median OOS return -11.88% does not beat spot baseline 1.66%; max drawdown 58.82% exceeds limit 25.00%; sharpe -1.079 below minimum 0.000; profitable windows 30.3% below minimum 40.0%
- `ema9/21-adx20-long_short-futuresx5`: median OOS return -23.09% does not beat spot baseline 1.66%; max drawdown 78.06% exceeds limit 25.00%; sharpe -1.198 below minimum 0.000; profitable windows 27.3% below minimum 40.0%
- `ema9/21-adx25-long_only-spot`: median OOS return -2.80% does not beat spot baseline 1.66%; sharpe -0.375 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema9/21-adx25-long_only-futuresx1`: median OOS return -2.82% does not beat spot baseline 1.66%; sharpe -0.455 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx25-long_only-futuresx2`: median OOS return -5.73% does not beat spot baseline 1.66%; max drawdown 37.72% exceeds limit 25.00%; sharpe -0.484 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx25-long_only-futuresx3`: median OOS return -8.73% does not beat spot baseline 1.66%; max drawdown 51.38% exceeds limit 25.00%; sharpe -0.516 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx25-long_only-futuresx5`: median OOS return -14.92% does not beat spot baseline 1.66%; max drawdown 71.07% exceeds limit 25.00%; sharpe -0.591 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx25-long_short-spot`: median OOS return -2.80% does not beat spot baseline 1.66%; sharpe -0.375 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema9/21-adx25-long_short-futuresx1`: median OOS return -4.00% does not beat spot baseline 1.66%; max drawdown 29.03% exceeds limit 25.00%; sharpe -0.950 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema9/21-adx25-long_short-futuresx2`: median OOS return -8.07% does not beat spot baseline 1.66%; max drawdown 48.92% exceeds limit 25.00%; sharpe -1.041 below minimum 0.000; profitable windows 30.3% below minimum 40.0%
- `ema9/21-adx25-long_short-futuresx3`: median OOS return -12.30% does not beat spot baseline 1.66%; max drawdown 62.98% exceeds limit 25.00%; sharpe -1.129 below minimum 0.000; profitable windows 30.3% below minimum 40.0%
- `ema9/21-adx25-long_short-futuresx5`: median OOS return -21.43% does not beat spot baseline 1.66%; max drawdown 80.48% exceeds limit 25.00%; sharpe -1.295 below minimum 0.000; profitable windows 24.2% below minimum 40.0%
- `ema9/21-adx30-long_only-spot`: median OOS return -1.30% does not beat spot baseline 1.66%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_only-futuresx1`: median OOS return -1.30% does not beat spot baseline 1.66%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_only-futuresx2`: median OOS return -2.69% does not beat spot baseline 1.66%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_only-futuresx3`: median OOS return -4.16% does not beat spot baseline 1.66%; max drawdown 34.45% exceeds limit 25.00%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_only-futuresx5`: median OOS return -7.34% does not beat spot baseline 1.66%; max drawdown 51.50% exceeds limit 25.00%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_short-spot`: median OOS return -1.30% does not beat spot baseline 1.66%; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_short-futuresx1`: median OOS return -2.07% does not beat spot baseline 1.66%; sharpe -0.287 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema9/21-adx30-long_short-futuresx2`: median OOS return -4.24% does not beat spot baseline 1.66%; max drawdown 35.07% exceeds limit 25.00%; sharpe -0.355 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema9/21-adx30-long_short-futuresx3`: median OOS return -7.69% does not beat spot baseline 1.66%; max drawdown 47.42% exceeds limit 25.00%; sharpe -0.420 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema9/21-adx30-long_short-futuresx5`: median OOS return -13.63% does not beat spot baseline 1.66%; max drawdown 65.85% exceeds limit 25.00%; sharpe -0.544 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx20-long_only-spot`: median OOS return -2.34% does not beat spot baseline 1.66%
- `ema12/26-adx20-long_only-futuresx1`: median OOS return -2.36% does not beat spot baseline 1.66%
- `ema12/26-adx20-long_only-futuresx2`: median OOS return -5.49% does not beat spot baseline 1.66%; max drawdown 28.49% exceeds limit 25.00%
- `ema12/26-adx20-long_only-futuresx3`: median OOS return -8.59% does not beat spot baseline 1.66%; max drawdown 40.12% exceeds limit 25.00%
- `ema12/26-adx20-long_only-futuresx5`: median OOS return -15.24% does not beat spot baseline 1.66%; max drawdown 58.98% exceeds limit 25.00%
- `ema12/26-adx20-long_short-spot`: median OOS return -2.34% does not beat spot baseline 1.66%
- `ema12/26-adx20-long_short-futuresx1`: median OOS return -2.69% does not beat spot baseline 1.66%; max drawdown 25.16% exceeds limit 25.00%; sharpe -0.557 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema12/26-adx20-long_short-futuresx2`: median OOS return -6.95% does not beat spot baseline 1.66%; max drawdown 44.38% exceeds limit 25.00%; sharpe -0.643 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx20-long_short-futuresx3`: median OOS return -12.69% does not beat spot baseline 1.66%; max drawdown 58.99% exceeds limit 25.00%; sharpe -0.727 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx20-long_short-futuresx5`: median OOS return -24.59% does not beat spot baseline 1.66%; max drawdown 78.29% exceeds limit 25.00%; sharpe -0.892 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_only-spot`: median OOS return -2.51% does not beat spot baseline 1.66%; sharpe -0.119 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_only-futuresx1`: median OOS return -2.77% does not beat spot baseline 1.66%; sharpe -0.199 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_only-futuresx2`: median OOS return -5.60% does not beat spot baseline 1.66%; sharpe -0.246 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_only-futuresx3`: median OOS return -8.49% does not beat spot baseline 1.66%; max drawdown 34.59% exceeds limit 25.00%; sharpe -0.294 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_only-futuresx5`: median OOS return -14.39% does not beat spot baseline 1.66%; max drawdown 51.83% exceeds limit 25.00%; sharpe -0.400 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_short-spot`: median OOS return -2.51% does not beat spot baseline 1.66%; sharpe -0.119 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx25-long_short-futuresx1`: median OOS return -3.02% does not beat spot baseline 1.66%; sharpe -0.444 below minimum 0.000
- `ema12/26-adx25-long_short-futuresx2`: median OOS return -6.21% does not beat spot baseline 1.66%; max drawdown 34.21% exceeds limit 25.00%; sharpe -0.536 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema12/26-adx25-long_short-futuresx3`: median OOS return -9.54% does not beat spot baseline 1.66%; max drawdown 47.04% exceeds limit 25.00%; sharpe -0.628 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema12/26-adx25-long_short-futuresx5`: median OOS return -16.55% does not beat spot baseline 1.66%; max drawdown 66.28% exceeds limit 25.00%; sharpe -0.816 below minimum 0.000; profitable windows 33.3% below minimum 40.0%
- `ema12/26-adx30-long_only-spot`: median OOS return -1.24% does not beat spot baseline 1.66%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_only-futuresx1`: median OOS return -1.26% does not beat spot baseline 1.66%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_only-futuresx2`: median OOS return -2.51% does not beat spot baseline 1.66%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_only-futuresx3`: median OOS return -3.76% does not beat spot baseline 1.66%; max drawdown 34.96% exceeds limit 25.00%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_only-futuresx5`: median OOS return -6.37% does not beat spot baseline 1.66%; max drawdown 52.73% exceeds limit 25.00%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_short-spot`: median OOS return -1.24% does not beat spot baseline 1.66%; profitable windows 36.4% below minimum 40.0%
- `ema12/26-adx30-long_short-futuresx1`: median OOS return -2.79% does not beat spot baseline 1.66%; sharpe -0.273 below minimum 0.000
- `ema12/26-adx30-long_short-futuresx2`: median OOS return -5.70% does not beat spot baseline 1.66%; max drawdown 38.93% exceeds limit 25.00%; sharpe -0.330 below minimum 0.000
- `ema12/26-adx30-long_short-futuresx3`: median OOS return -8.73% does not beat spot baseline 1.66%; max drawdown 52.41% exceeds limit 25.00%; sharpe -0.386 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema12/26-adx30-long_short-futuresx5`: median OOS return -15.07% does not beat spot baseline 1.66%; max drawdown 71.47% exceeds limit 25.00%; sharpe -0.498 below minimum 0.000; profitable windows 36.4% below minimum 40.0%
- `ema20/50-adx20-long_only-spot`: median OOS return -0.44% does not beat spot baseline 1.66%
- `ema20/50-adx20-long_only-futuresx1`: median OOS return -0.55% does not beat spot baseline 1.66%
- `ema20/50-adx20-long_only-futuresx2`: median OOS return -1.32% does not beat spot baseline 1.66%; max drawdown 27.09% exceeds limit 25.00%
- `ema20/50-adx20-long_only-futuresx3`: median OOS return -2.29% does not beat spot baseline 1.66%; max drawdown 37.74% exceeds limit 25.00%
- `ema20/50-adx20-long_only-futuresx5`: median OOS return -4.81% does not beat spot baseline 1.66%; max drawdown 54.80% exceeds limit 25.00%; profitable windows 39.4% below minimum 40.0%
- `ema20/50-adx20-long_short-spot`: median OOS return -0.44% does not beat spot baseline 1.66%
- `ema20/50-adx20-long_short-futuresx1`: median OOS return 1.32% does not beat spot baseline 1.66%
- `ema20/50-adx20-long_short-futuresx2`: max drawdown 42.14% exceeds limit 25.00%
- `ema20/50-adx20-long_short-futuresx3`: max drawdown 55.55% exceeds limit 25.00%
- `ema20/50-adx20-long_short-futuresx5`: median OOS return -0.86% does not beat spot baseline 1.66%; max drawdown 76.34% exceeds limit 25.00%; sharpe -0.119 below minimum 0.000
- `ema20/50-adx25-long_only-spot`: median OOS return -1.74% does not beat spot baseline 1.66%
- `ema20/50-adx25-long_only-futuresx1`: median OOS return -2.04% does not beat spot baseline 1.66%
- `ema20/50-adx25-long_only-futuresx2`: median OOS return -4.30% does not beat spot baseline 1.66%; profitable windows 39.4% below minimum 40.0%
- `ema20/50-adx25-long_only-futuresx3`: median OOS return -6.79% does not beat spot baseline 1.66%; max drawdown 31.68% exceeds limit 25.00%; profitable windows 39.4% below minimum 40.0%
- `ema20/50-adx25-long_only-futuresx5`: median OOS return -12.38% does not beat spot baseline 1.66%; max drawdown 47.26% exceeds limit 25.00%; sharpe -0.025 below minimum 0.000; profitable windows 39.4% below minimum 40.0%
- `ema20/50-adx25-long_short-spot`: median OOS return -1.74% does not beat spot baseline 1.66%
- `ema20/50-adx25-long_short-futuresx1`: median OOS return -3.14% does not beat spot baseline 1.66%; sharpe -0.178 below minimum 0.000
- `ema20/50-adx25-long_short-futuresx2`: median OOS return -6.85% does not beat spot baseline 1.66%; max drawdown 41.36% exceeds limit 25.00%; sharpe -0.261 below minimum 0.000
- `ema20/50-adx25-long_short-futuresx3`: median OOS return -10.69% does not beat spot baseline 1.66%; max drawdown 56.44% exceeds limit 25.00%; sharpe -0.352 below minimum 0.000
- `ema20/50-adx25-long_short-futuresx5`: median OOS return -18.40% does not beat spot baseline 1.66%; max drawdown 77.67% exceeds limit 25.00%; sharpe -0.561 below minimum 0.000
- `ema20/50-adx30-long_only-spot`: median OOS return -1.24% does not beat spot baseline 1.66%
- `ema20/50-adx30-long_only-futuresx1`: median OOS return -1.25% does not beat spot baseline 1.66%
- `ema20/50-adx30-long_only-futuresx2`: median OOS return -2.53% does not beat spot baseline 1.66%; max drawdown 25.92% exceeds limit 25.00%
- `ema20/50-adx30-long_only-futuresx3`: median OOS return -3.96% does not beat spot baseline 1.66%; max drawdown 36.96% exceeds limit 25.00%
- `ema20/50-adx30-long_only-futuresx5`: median OOS return -7.13% does not beat spot baseline 1.66%; max drawdown 55.68% exceeds limit 25.00%
- `ema20/50-adx30-long_short-spot`: median OOS return -1.24% does not beat spot baseline 1.66%
- `ema20/50-adx30-long_short-futuresx1`: median OOS return -3.22% does not beat spot baseline 1.66%; sharpe -0.369 below minimum 0.000
- `ema20/50-adx30-long_short-futuresx2`: median OOS return -6.44% does not beat spot baseline 1.66%; max drawdown 39.97% exceeds limit 25.00%; sharpe -0.431 below minimum 0.000
- `ema20/50-adx30-long_short-futuresx3`: median OOS return -9.64% does not beat spot baseline 1.66%; max drawdown 53.74% exceeds limit 25.00%; sharpe -0.496 below minimum 0.000
- `ema20/50-adx30-long_short-futuresx5`: median OOS return -16.00% does not beat spot baseline 1.66%; max drawdown 73.28% exceeds limit 25.00%; sharpe -0.632 below minimum 0.000

---

*Research tooling only — not investment advice. Read-only: no exchange credentials, no order placement, no mainnet execution anywhere in this code.*
