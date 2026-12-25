# Quant desk round 2: past data as information, 43 trials counted

**No verdict.** Both rules were written after reading the results of round 1 on these same days, so a good number here proves nothing. Only forward days from 2026-12-26 count. Rules: `strategy/research/desk/registry/PREREGISTRATION.md`, round 2.

All numbers are net of fees, slippage and funding. Seen period: 2025-01-01 to 2026-12-24, the holdout of round 1.

| Rule | Days | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|---|
| S11 | all | 8.0% | 8.30 | 0.7% | 3.3 |
| S11 benchmark `tbill` | all | 3.0% | - | 0.0% | - |
| S11 | to 2024-12-31 | 10.7% | 9.58 | 0.7% | - |
| S11 benchmark `tbill` | to 2024-12-31 | 2.6% | - | 0.0% | - |
| S11 | seen period | 1.5% | 7.26 | 0.3% | - |
| S11 benchmark `tbill` | seen period | 4.1% | - | 0.0% | - |
| S12 | all | 28.9% | 0.79 | 58.0% | 44.7 |
| S12 benchmark `S01:n=20,top=10` | all | 26.3% | 0.74 | 61.6% | - |
| S12 | to 2024-12-31 | 50.4% | 1.08 | 55.5% | - |
| S12 benchmark `S01:n=20,top=10` | to 2024-12-31 | 45.0% | 1.01 | 61.6% | - |
| S12 | seen period | -25.2% | -0.86 | 51.8% | - |
| S12 benchmark `S01:n=20,top=10` | seen period | -22.6% | -0.69 | 51.9% | - |

## S11 BTC and ETH funding carry with a wide band

- Parameters: n 30, enter 0.08, leave 0.0, reset 0.25; first day 2020-01-01
- Deflated Sharpe probability with 43 trials: 1.000 (asks whether the Sharpe is above the best one expected from that many trials without skill, not whether the rule beats its benchmark)
- Daily lead over the benchmark: p = 0.00, not corrected
- Doubled costs: CAGR 7.6%; one more day of delay: 8.1%
- Sum of daily contributions: price -0.1%, funding 56.9%, fee -1.7%, slippage -1.2%
- Mean exposure (all legs added): 104%
- By year, benchmark in brackets: 2020 15.2% (0.4%) | 2021 25.4% (0.0%) | 2022 1.4% (2.1%) | 2023 5.1% (5.3%) | 2024 8.3% (5.3%) | 2025 3.0% (4.3%) | 2026 -0.1% (3.9%)

## S12 Trend filter on the calmest coins

- Parameters: n 20, top 10, calm 60, pool 30; first day 2018-01-01
- Deflated Sharpe probability with 43 trials: 0.000 (asks whether the Sharpe is above the best one expected from that many trials without skill, not whether the rule beats its benchmark)
- Daily lead over the benchmark: p = 0.76, not corrected
- Doubled costs: CAGR 17.0%; one more day of delay: 20.4%
- Sum of daily contributions: price 407.8%, fee -40.2%, slippage -47.0%
- Mean exposure (all legs added): 46%
- By year, benchmark in brackets: 2018 -23.7% (-24.9%) | 2019 41.8% (36.3%) | 2020 246.4% (200.7%) | 2021 203.8% (199.9%) | 2022 -37.7% (-49.1%) | 2023 58.3% (88.5%) | 2024 54.9% (52.5%) | 2025 -37.5% (-28.7%) | 2026 -9.9% (-15.6%)

The limits of round 1 apply: one exchange, daily closes, assumed slippage, no margin calls.

Data fingerprint: `b8664161e67bbd8a`. Statistics derived from Binance market data (data.binance.vision, CC BY-NC-SA 4.0), the US Treasury and the Federal Reserve Board. This folder is shared under the same licence, for non-commercial use. Not investment advice.
