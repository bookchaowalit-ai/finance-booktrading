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

Deflated Sharpe corrects for 90 OOS-compared trial(s) (grid of 90). Samples: every 1. window (non-overlapping). Significance gate: max p off, min deflated Sharpe P off. Few windows give wide intervals; treat a non-significant result as unproven, not as zero edge.

| Variant | t | p (t) | p (bootstrap) | Sharpe 95% CI | Win rate 95% CI | Deflated Sharpe P |
|---|---|---|---|---|---|---|
| spot-buy-and-hold-after-costs | 1.10 | 0.278 | 0.239 | -0.44 .. 1.78 | 41%..73% | - |
| ema9/21-adx20-long_only-spot | 0.26 | 0.798 | 0.814 | -1.03 .. 1.35 | 30%..62% | 0.039 |
| ema9/21-adx20-long_only-futuresx1 | 0.10 | 0.923 | 0.925 | -1.14 .. 1.26 | 30%..62% | 0.029 |
| ema9/21-adx20-long_only-futuresx2 | 0.02 | 0.986 | 0.984 | -1.20 .. 1.22 | 30%..62% | 0.025 |
| ema9/21-adx20-long_only-futuresx3 | -0.06 | 0.949 | 0.950 | -1.25 .. 1.18 | 30%..62% | 0.021 |
| ema9/21-adx20-long_only-futuresx5 | -0.24 | 0.815 | 0.821 | -1.37 .. 1.09 | 30%..62% | 0.015 |
| ema9/21-adx20-long_short-spot | 0.26 | 0.798 | 0.814 | -1.03 .. 1.35 | 30%..62% | 0.039 |
| ema9/21-adx20-long_short-futuresx1 | -1.55 | 0.132 | 0.114 | -2.25 .. 0.38 | 22%..53% | 0.001 |
| ema9/21-adx20-long_short-futuresx2 | -1.67 | 0.105 | 0.088 | -2.37 .. 0.34 | 20%..50% | 0.001 |
| ema9/21-adx20-long_short-futuresx3 | -1.78 | 0.085 | 0.071 | -2.48 .. 0.32 | 17%..47% | 0.001 |
| ema9/21-adx20-long_short-futuresx5 | -1.97 | 0.057 | 0.050 | -2.68 .. 0.28 | 15%..44% | 0.001 |
| ema9/21-adx25-long_only-spot | -0.62 | 0.542 | 0.534 | -1.64 .. 0.89 | 22%..53% | 0.007 |
| ema9/21-adx25-long_only-futuresx1 | -0.75 | 0.459 | 0.450 | -1.74 .. 0.83 | 20%..50% | 0.005 |
| ema9/21-adx25-long_only-futuresx2 | -0.80 | 0.431 | 0.419 | -1.78 .. 0.81 | 20%..50% | 0.005 |
| ema9/21-adx25-long_only-futuresx3 | -0.85 | 0.401 | 0.388 | -1.83 .. 0.80 | 20%..50% | 0.005 |
| ema9/21-adx25-long_only-futuresx5 | -0.97 | 0.338 | 0.321 | -1.95 .. 0.77 | 20%..50% | 0.004 |
| ema9/21-adx25-long_short-spot | -0.62 | 0.542 | 0.534 | -1.64 .. 0.89 | 22%..53% | 0.007 |
| ema9/21-adx25-long_short-futuresx1 | -1.56 | 0.127 | 0.117 | -2.23 .. 0.33 | 20%..50% | 0.000 |
| ema9/21-adx25-long_short-futuresx2 | -1.72 | 0.096 | 0.087 | -2.35 .. 0.27 | 17%..47% | 0.000 |
| ema9/21-adx25-long_short-futuresx3 | -1.86 | 0.072 | 0.066 | -2.48 .. 0.22 | 17%..47% | 0.000 |
| ema9/21-adx25-long_short-futuresx5 | -2.13 | 0.041 | 0.034 | -2.74 .. 0.15 | 13%..41% | 0.000 |
| ema9/21-adx30-long_only-spot | 0.47 | 0.641 | 0.652 | -0.87 .. 1.44 | 25%..56% | 0.056 |
| ema9/21-adx30-long_only-futuresx1 | 0.37 | 0.712 | 0.726 | -0.94 .. 1.39 | 25%..56% | 0.047 |
| ema9/21-adx30-long_only-futuresx2 | 0.34 | 0.739 | 0.755 | -0.96 .. 1.37 | 25%..56% | 0.044 |
| ema9/21-adx30-long_only-futuresx3 | 0.30 | 0.767 | 0.784 | -0.99 .. 1.35 | 25%..56% | 0.041 |
| ema9/21-adx30-long_only-futuresx5 | 0.22 | 0.828 | 0.848 | -1.04 .. 1.31 | 25%..56% | 0.035 |
| ema9/21-adx30-long_short-spot | 0.47 | 0.641 | 0.652 | -0.87 .. 1.44 | 25%..56% | 0.056 |
| ema9/21-adx30-long_short-futuresx1 | -0.47 | 0.639 | 0.646 | -1.53 .. 0.96 | 25%..56% | 0.009 |
| ema9/21-adx30-long_short-futuresx2 | -0.59 | 0.562 | 0.564 | -1.62 .. 0.90 | 22%..53% | 0.007 |
| ema9/21-adx30-long_short-futuresx3 | -0.69 | 0.494 | 0.497 | -1.70 .. 0.86 | 22%..53% | 0.006 |
| ema9/21-adx30-long_short-futuresx5 | -0.90 | 0.377 | 0.382 | -1.86 .. 0.77 | 22%..53% | 0.004 |
| ema12/26-adx20-long_only-spot | 0.60 | 0.551 | 0.544 | -0.78 .. 1.51 | 33%..65% | 0.071 |
| ema12/26-adx20-long_only-futuresx1 | 0.45 | 0.655 | 0.655 | -0.88 .. 1.43 | 33%..65% | 0.054 |
| ema12/26-adx20-long_only-futuresx2 | 0.36 | 0.724 | 0.724 | -0.95 .. 1.38 | 33%..65% | 0.046 |
| ema12/26-adx20-long_only-futuresx3 | 0.26 | 0.797 | 0.807 | -1.02 .. 1.34 | 30%..62% | 0.038 |
| ema12/26-adx20-long_only-futuresx5 | 0.06 | 0.954 | 0.950 | -1.17 .. 1.24 | 30%..62% | 0.026 |
| ema12/26-adx20-long_short-spot | 0.60 | 0.551 | 0.544 | -0.78 .. 1.51 | 33%..65% | 0.071 |
| ema12/26-adx20-long_short-futuresx1 | -0.92 | 0.366 | 0.356 | -1.82 .. 0.70 | 25%..56% | 0.003 |
| ema12/26-adx20-long_short-futuresx2 | -1.06 | 0.298 | 0.284 | -1.92 .. 0.64 | 22%..53% | 0.002 |
| ema12/26-adx20-long_short-futuresx3 | -1.20 | 0.240 | 0.220 | -2.03 .. 0.58 | 20%..50% | 0.002 |
| ema12/26-adx20-long_short-futuresx5 | -1.47 | 0.152 | 0.132 | -2.25 .. 0.47 | 20%..50% | 0.001 |
| ema12/26-adx25-long_only-spot | -0.20 | 0.846 | 0.845 | -1.36 .. 1.12 | 20%..50% | 0.017 |
| ema12/26-adx25-long_only-futuresx1 | -0.33 | 0.745 | 0.742 | -1.46 .. 1.06 | 20%..50% | 0.014 |
| ema12/26-adx25-long_only-futuresx2 | -0.40 | 0.688 | 0.677 | -1.52 .. 1.03 | 20%..50% | 0.012 |
| ema12/26-adx25-long_only-futuresx3 | -0.48 | 0.631 | 0.623 | -1.58 .. 1.00 | 20%..50% | 0.011 |
| ema12/26-adx25-long_only-futuresx5 | -0.66 | 0.515 | 0.508 | -1.72 .. 0.92 | 20%..50% | 0.008 |
| ema12/26-adx25-long_short-spot | -0.20 | 0.846 | 0.845 | -1.36 .. 1.12 | 20%..50% | 0.017 |
| ema12/26-adx25-long_short-futuresx1 | -0.73 | 0.470 | 0.457 | -1.69 .. 0.80 | 27%..59% | 0.004 |
| ema12/26-adx25-long_short-futuresx2 | -0.88 | 0.384 | 0.372 | -1.80 .. 0.73 | 25%..56% | 0.003 |
| ema12/26-adx25-long_short-futuresx3 | -1.03 | 0.308 | 0.299 | -1.91 .. 0.66 | 25%..56% | 0.002 |
| ema12/26-adx25-long_short-futuresx5 | -1.34 | 0.188 | 0.175 | -2.16 .. 0.53 | 20%..50% | 0.001 |
| ema12/26-adx30-long_only-spot | 0.46 | 0.648 | 0.660 | -0.87 .. 1.43 | 22%..53% | 0.054 |
| ema12/26-adx30-long_only-futuresx1 | 0.37 | 0.715 | 0.724 | -0.94 .. 1.38 | 22%..53% | 0.046 |
| ema12/26-adx30-long_only-futuresx2 | 0.33 | 0.742 | 0.747 | -0.96 .. 1.37 | 22%..53% | 0.043 |
| ema12/26-adx30-long_only-futuresx3 | 0.29 | 0.770 | 0.778 | -0.99 .. 1.35 | 22%..53% | 0.040 |
| ema12/26-adx30-long_only-futuresx5 | 0.22 | 0.828 | 0.833 | -1.04 .. 1.31 | 22%..53% | 0.035 |
| ema12/26-adx30-long_short-spot | 0.46 | 0.648 | 0.660 | -0.87 .. 1.43 | 22%..53% | 0.054 |
| ema12/26-adx30-long_short-futuresx1 | -0.45 | 0.656 | 0.649 | -1.50 .. 0.96 | 30%..62% | 0.009 |
| ema12/26-adx30-long_short-futuresx2 | -0.54 | 0.591 | 0.577 | -1.57 .. 0.91 | 30%..62% | 0.007 |
| ema12/26-adx30-long_short-futuresx3 | -0.64 | 0.530 | 0.522 | -1.63 .. 0.86 | 25%..56% | 0.006 |
| ema12/26-adx30-long_short-futuresx5 | -0.82 | 0.419 | 0.406 | -1.77 .. 0.77 | 22%..53% | 0.004 |
| ema20/50-adx20-long_only-spot | 1.47 | 0.152 | 0.124 | -0.12 .. 1.90 | 33%..65% | 0.260 |
| ema20/50-adx20-long_only-futuresx1 | 1.34 | 0.189 | 0.164 | -0.21 .. 1.84 | 27%..59% | 0.218 |
| ema20/50-adx20-long_only-futuresx2 | 1.28 | 0.211 | 0.184 | -0.24 .. 1.80 | 27%..59% | 0.195 |
| ema20/50-adx20-long_only-futuresx3 | 1.21 | 0.235 | 0.213 | -0.28 .. 1.75 | 27%..59% | 0.174 |
| ema20/50-adx20-long_only-futuresx5 | 1.08 | 0.288 | 0.270 | -0.36 .. 1.67 | 25%..56% | 0.136 |
| ema20/50-adx20-long_short-spot | 1.47 | 0.152 | 0.124 | -0.12 .. 1.90 | 33%..65% | 0.260 |
| ema20/50-adx20-long_short-futuresx1 | 0.31 | 0.755 | 0.743 | -1.01 .. 1.40 | 35%..67% | 0.047 |
| ema20/50-adx20-long_short-futuresx2 | 0.19 | 0.850 | 0.842 | -1.09 .. 1.32 | 35%..67% | 0.036 |
| ema20/50-adx20-long_short-futuresx3 | 0.06 | 0.949 | 0.947 | -1.17 .. 1.24 | 35%..67% | 0.027 |
| ema20/50-adx20-long_short-futuresx5 | -0.20 | 0.846 | 0.846 | -1.34 .. 1.10 | 33%..65% | 0.016 |
| ema20/50-adx25-long_only-spot | 0.28 | 0.778 | 0.765 | -0.99 .. 1.34 | 27%..59% | 0.038 |
| ema20/50-adx25-long_only-futuresx1 | 0.17 | 0.867 | 0.847 | -1.08 .. 1.28 | 27%..59% | 0.032 |
| ema20/50-adx25-long_only-futuresx2 | 0.12 | 0.907 | 0.896 | -1.12 .. 1.26 | 25%..56% | 0.029 |
| ema20/50-adx25-long_only-futuresx3 | 0.07 | 0.948 | 0.939 | -1.16 .. 1.24 | 25%..56% | 0.026 |
| ema20/50-adx25-long_only-futuresx5 | -0.04 | 0.967 | 0.964 | -1.24 .. 1.19 | 25%..56% | 0.022 |
| ema20/50-adx25-long_short-spot | 0.28 | 0.778 | 0.765 | -0.99 .. 1.34 | 27%..59% | 0.038 |
| ema20/50-adx25-long_short-futuresx1 | -0.29 | 0.772 | 0.769 | -1.39 .. 1.04 | 30%..62% | 0.012 |
| ema20/50-adx25-long_short-futuresx2 | -0.43 | 0.671 | 0.657 | -1.48 .. 0.96 | 30%..62% | 0.009 |
| ema20/50-adx25-long_short-futuresx3 | -0.58 | 0.567 | 0.547 | -1.58 .. 0.88 | 30%..62% | 0.006 |
| ema20/50-adx25-long_short-futuresx5 | -0.92 | 0.363 | 0.339 | -1.82 .. 0.70 | 27%..59% | 0.003 |
| ema20/50-adx30-long_only-spot | 0.62 | 0.541 | 0.545 | -0.75 .. 1.50 | 27%..59% | 0.070 |
| ema20/50-adx30-long_only-futuresx1 | 0.53 | 0.599 | 0.595 | -0.81 .. 1.46 | 27%..59% | 0.060 |
| ema20/50-adx30-long_only-futuresx2 | 0.50 | 0.618 | 0.615 | -0.83 .. 1.44 | 27%..59% | 0.057 |
| ema20/50-adx30-long_only-futuresx3 | 0.48 | 0.637 | 0.640 | -0.85 .. 1.43 | 27%..59% | 0.054 |
| ema20/50-adx30-long_only-futuresx5 | 0.42 | 0.680 | 0.688 | -0.89 .. 1.39 | 27%..59% | 0.048 |
| ema20/50-adx30-long_short-spot | 0.62 | 0.541 | 0.545 | -0.75 .. 1.50 | 27%..59% | 0.070 |
| ema20/50-adx30-long_short-futuresx1 | -0.61 | 0.548 | 0.534 | -1.61 .. 0.88 | 27%..59% | 0.006 |
| ema20/50-adx30-long_short-futuresx2 | -0.71 | 0.483 | 0.478 | -1.69 .. 0.82 | 27%..59% | 0.005 |
| ema20/50-adx30-long_short-futuresx3 | -0.82 | 0.420 | 0.413 | -1.76 .. 0.77 | 27%..59% | 0.004 |
| ema20/50-adx30-long_short-futuresx5 | -1.04 | 0.306 | 0.298 | -1.92 .. 0.66 | 27%..59% | 0.002 |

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
