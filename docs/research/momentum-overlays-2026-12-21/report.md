# Trend-following backtest, 2018-07-22 to 2026-11-30 (daily, spot)

Research only, not investment advice. Read-only: public Binance spot bars, no credentials, no orders.
Basket: BTC, ETH, BNB, XRP, SOL at 1/N of the coins available; costs 15 bps per unit traded; signals traded 1 day(s) after the close that makes them; halves split at 2022-09-26.

| Strategy | CAGR | Sharpe | Max DD | Sharpe 1st half | Sharpe 2nd half | In market | Excess/day vs hold (p) | Deflated Sharpe prob. | Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| hold (basket) | 40.3% | 0.84 | 79.5% | 0.96 | 0.70 | 100% |  |  |  |
| BTC hold | 28.3% | 0.72 | 76.6% | 0.68 | 0.82 | 100% |  |  |  |
| sma50 | 62.3% | 1.32 | 52.2% | 1.66 | 0.86 | 50% | -0.005% (0.92) | 1.00 | PASS |
| sma100 | 49.3% | 1.10 | 56.1% | 1.42 | 0.66 | 51% | -0.025% (0.58) | 0.99 | FAIL |
| sma200 | 42.8% | 0.98 | 55.1% | 1.26 | 0.60 | 51% | -0.035% (0.42) | 0.97 | FAIL |
| tsmom90 | 36.0% | 0.87 | 63.5% | 1.15 | 0.47 | 53% | -0.045% (0.28) | 0.94 | FAIL |
| tsmom180 | 36.1% | 0.86 | 58.5% | 1.09 | 0.56 | 54% | -0.045% (0.27) | 0.94 | FAIL |
| ens | 55.4% | 1.24 | 51.2% | 1.59 | 0.79 | 50% | -0.019% (0.67) | 1.00 | PASS |
| sma50_vt | 39.1% | 1.27 | 42.7% | 1.63 | 0.88 | 37% | -0.062% (0.24) | 1.00 | PASS |
| ens_vt | 36.2% | 1.25 | 40.1% | 1.63 | 0.83 | 37% | -0.069% (0.17) | 1.00 | PASS |
| hold_vt | 29.0% | 0.78 | 63.8% | 0.82 | 0.73 | 73% | -0.065% (0.03) | 0.91 | FAIL |

## Return by calendar year

| Strategy | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| hold (basket) | -59% | 33% | 223% | 801% | -71% | 182% | 133% | -5% | -40% |
| BTC hold | -50% | 94% | 302% | 60% | -64% | 156% | 121% | -6% | -32% |
| sma50 | -21% | 56% | 172% | 683% | -39% | 131% | 49% | 13% | -7% |
| sma100 | -15% | 72% | 111% | 462% | -34% | 54% | 58% | 8% | -5% |
| sma200 | -3% | 32% | 102% | 382% | -29% | 69% | 55% | -6% | -9% |
| tsmom90 | -16% | 72% | 41% | 513% | -39% | 28% | 83% | 4% | -30% |
| tsmom180 | -15% | -6% | 98% | 538% | -36% | 75% | 68% | -24% | -9% |
| ens | -16% | 52% | 163% | 507% | -34% | 95% | 60% | 1% | -6% |
| sma50_vt | -18% | 39% | 143% | 189% | -33% | 86% | 48% | 13% | -6% |
| ens_vt | -13% | 39% | 133% | 152% | -27% | 64% | 55% | 5% | -5% |
| hold_vt | -51% | 28% | 187% | 223% | -55% | 120% | 117% | 3% | -36% |

## Gate failures

- sma100: Sharpe not above hold in the second half
- sma200: Sharpe not above hold in the second half
- tsmom90: Sharpe not above hold in the second half; deflated Sharpe probability < 0.95
- tsmom180: Sharpe not above hold in the second half; deflated Sharpe probability < 0.95
- hold_vt: Sharpe not above hold in the first half; deflated Sharpe probability < 0.95
