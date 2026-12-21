# Trend-following backtest, 2018-07-21 to 2026-11-30 (daily, spot)

Research only, not investment advice. Read-only: public Binance spot bars, no credentials, no orders.
Basket: BTC, ETH, BNB, XRP, SOL at 1/N of the coins available; costs 15 bps per unit traded; halves split at 2022-09-25.

| Strategy | CAGR | Sharpe | Max DD | Sharpe 1st half | Sharpe 2nd half | In market | Excess/day vs hold (p) | Deflated Sharpe prob. | Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| hold (basket) | 41.8% | 0.85 | 79.3% | 0.98 | 0.71 | 100% |  |  |  |
| BTC hold | 28.4% | 0.72 | 76.6% | 0.68 | 0.82 | 100% |  |  |  |
| sma50 | 68.0% | 1.41 | 48.1% | 1.67 | 1.09 | 50% | 0.001% (0.99) | 1.00 | PASS |
| sma100 | 43.3% | 1.02 | 62.1% | 1.28 | 0.66 | 50% | -0.040% (0.39) | 0.98 | FAIL |
| sma200 | 47.1% | 1.05 | 52.6% | 1.33 | 0.68 | 51% | -0.030% (0.50) | 0.98 | FAIL |
| tsmom90 | 28.8% | 0.76 | 69.4% | 0.99 | 0.45 | 53% | -0.064% (0.14) | 0.91 | FAIL |
| tsmom180 | 36.1% | 0.86 | 59.3% | 1.13 | 0.50 | 54% | -0.048% (0.25) | 0.95 | FAIL |

## Return by calendar year

| Strategy | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| hold (basket) | -59% | 34% | 225% | 821% | -71% | 184% | 135% | -4% | -40% |
| BTC hold | -50% | 94% | 302% | 60% | -64% | 156% | 121% | -6% | -32% |
| sma50 | -21% | 66% | 187% | 623% | -34% | 94% | 72% | 23% | 3% |
| sma100 | -5% | 78% | 65% | 406% | -39% | 39% | 63% | 5% | -2% |
| sma200 | -4% | 45% | 87% | 407% | -22% | 65% | 73% | -11% | -4% |
| tsmom90 | -12% | 63% | 8% | 424% | -38% | 34% | 87% | -6% | -30% |
| tsmom180 | -18% | 5% | 96% | 548% | -42% | 77% | 65% | -25% | -5% |

## Gate failures

- sma100: Sharpe not above hold in the second half
- sma200: Sharpe not above hold in the second half
- tsmom90: Sharpe not above hold in the second half; deflated Sharpe probability < 0.95
- tsmom180: Sharpe not above hold in the second half; deflated Sharpe probability < 0.95
