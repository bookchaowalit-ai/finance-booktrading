# Quant desk round 1: 10 families, 41 trials counted

**0 of 10 families pass the gate** (none). A pass means worth paper trading. It does not mean the strategy is profitable.

Development to 2024-12-31, holdout to 2026-12-24. All numbers are net of fees, slippage and funding, on a universe that includes delisted coins. Rules: `strategy/research/desk/registry/PREREGISTRATION.md`, committed before the run.

## Leaderboard (by deflated Sharpe probability)

| Family | Chosen variant | Sharpe dev | Benchmark dev | Sharpe holdout | Benchmark holdout | Holdout return | Max DD | DSR prob. | PBO | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| S04 Funding carry, spot long and perpetual short | hurdle 0.0, top 10 | 5.43 | 20.75 | -7.88 | 278.72 | -6.0% | 6% | 0.826 | 0.59 | rejected |
| S01 Trend filter on a delisting-aware universe | n 20, top 10 | 1.01 | 0.40 | -0.69 | -0.52 | -39.8% | 62% | 0.000 | 0.49 | rejected |
| S05 Buy when funding is depressed | q 0.2 | 0.27 | 0.87 | 0.26 | -0.34 | 6.7% | 37% | 0.000 | 0.87 | rejected |
| S10 Low volatility coins, long only | n 60, top 30 | 0.86 | 0.36 | -0.60 | -0.68 | -56.3% | 80% | 0.000 | one variant | rejected |
| S08 Trend with a macro filter | series USDBROAD | 0.74 | 0.93 | 0.07 | -0.20 | -3.9% | 59% | 0.000 | one variant | rejected |
| S07 BTC against ETH ratio reversion | n 90 | 0.48 | 0.00 | -0.29 | 0.00 | -12.1% | 38% | 0.000 | 0.07 | rejected |
| S06 Volatility-managed BTC | n 30, target 0.4 | 0.85 | 0.75 | -0.64 | -0.48 | -48.8% | 65% | 0.000 | 0.76 | rejected |
| S02 Cross-section momentum, long only | look 28, top 30 | 0.78 | 0.36 | -1.15 | -0.68 | -89.0% | 97% | 0.000 | 0.22 | rejected |
| S09 Turn of the month in BTC | k 4 | 0.71 | 0.75 | -1.05 | -0.48 | -44.7% | 58% | 0.000 | 0.48 | rejected |
| S03 Cross-section short-term reversal, long only | look 7, top 30 | -0.86 | 0.36 | -1.35 | -0.68 | -95.1% | 100% | 0.000 | 0.64 | rejected |

For `S04` and `S07` the benchmark is a bill or cash, so the gate compares returns, not Sharpe.

## S01 Trend filter on a delisting-aware universe

- Rule: Hold each of the top N coins at 1/N while its close is above its n-day average, cash otherwise.
- Would be false if: The lead over holding disappears once delisted coins are in the universe.
- Verdict: **rejected**, fails point 2 deflated Sharpe; 3 overfitting; 4 holdout
- Full sample from 2018-01-01: CAGR 26.3% against -13.8% for `universe_hold`; Sharpe 0.74 (95% interval -0.02 to 1.44) against 0.24
- Daily lead over the benchmark: p = 0.47
- Doubled costs: Sharpe 0.56; one more day of delay: 0.70
- Sum of daily contributions: price 378%, fee -40%, slippage -36%
- Turnover 44 times a year, mean exposure 45%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 1.00, CAGR 45.2%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| n 20, top 5 | 39.4% | 0.93 | 59% | 45 |
| n 50, top 5 | 35.2% | 0.86 | 65% | 28 |
| n 100, top 5 | 14.1% | 0.52 | 79% | 22 |
| n 20, top 10 | 45.0% | 1.01 | 62% | 44 |
| n 50, top 10 | 40.1% | 0.93 | 63% | 28 |
| n 100, top 10 | 18.9% | 0.60 | 79% | 22 |
| n 20, top 20 | 41.7% | 0.97 | 59% | 45 |
| n 50, top 20 | 31.3% | 0.80 | 59% | 28 |
| n 100, top 20 | 15.9% | 0.55 | 72% | 22 |

By year, benchmark in brackets: 2018 -25% (-80%) | 2019 36% (9%) | 2020 201% (148%) | 2021 200% (254%) | 2022 -49% (-88%) | 2023 89% (97%) | 2024 53% (78%) | 2025 -29% (-34%) | 2026 -16% (-49%)

## S02 Cross-section momentum, long only

- Rule: Every 7 days hold the best fifth of the top 30 coins by past L-day return, equal weight.
- Would be false if: No gain over the equal-weight universe after costs.
- Verdict: **rejected**, fails point 2 deflated Sharpe; 4 holdout
- Full sample from 2018-01-01: CAGR -3.0% against -21.0% for `universe_hold`; Sharpe 0.44 (95% interval -0.24 to 1.12) against 0.17
- Daily lead over the benchmark: p = 0.07
- Doubled costs: Sharpe 0.34; one more day of delay: 0.42
- Sum of daily contributions: price 460%, fee -38%, slippage -48%, delisting -5%
- Turnover 42 times a year, mean exposure 100%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 0.95, CAGR 55.8%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| look 7, top 30 | 1.6% | 0.52 | 95% | 78 |
| look 14, top 30 | 15.6% | 0.65 | 95% | 56 |
| look 28, top 30 | 31.7% | 0.78 | 90% | 41 |
| look 56, top 30 | -4.6% | 0.47 | 96% | 32 |

By year, benchmark in brackets: 2018 -51% (-81%) | 2019 54% (0%) | 2020 372% (143%) | 2021 344% (259%) | 2022 -82% (-85%) | 2023 122% (97%) | 2024 12% (13%) | 2025 -64% (-59%) | 2026 -69% (-46%)

## S03 Cross-section short-term reversal, long only

- Rule: Every day hold the worst fifth of the top 30 coins by past L-day return, equal weight.
- Would be false if: Turnover cost is larger than the rebound.
- Verdict: **rejected**, fails point 1 development; 2 deflated Sharpe; 3 overfitting; 4 holdout; 5 costs and delay
- Full sample from 2018-01-01: CAGR -75.9% against -21.0% for `universe_hold`; Sharpe -0.95 (95% interval -1.56 to -0.40) against 0.17
- Daily lead over the benchmark: p = 0.00
- Doubled costs: Sharpe -1.54; one more day of delay: -0.72
- Sum of daily contributions: price -298%, fee -214%, slippage -307%, delisting -15%
- Turnover 238 times a year, mean exposure 100%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe -0.49, CAGR -64.9%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| look 1, top 30 | -84.9% | -1.36 | 100% | 567 |
| look 3, top 30 | -76.9% | -0.91 | 100% | 361 |
| look 7, top 30 | -75.2% | -0.86 | 100% | 239 |

By year, benchmark in brackets: 2018 -97% (-81%) | 2019 -76% (0%) | 2020 -48% (143%) | 2021 -30% (259%) | 2022 -97% (-85%) | 2023 11% (97%) | 2024 -33% (13%) | 2025 -74% (-59%) | 2026 -81% (-46%)

## S04 Funding carry, spot long and perpetual short

- Rule: For each of the top 10 coins with a perpetual, hold spot long and perpetual short at 1/10 while the mean funding of the last 7 days is above h a year.
- Would be false if: Net return on capital is below the Treasury bill.
- Verdict: **rejected**, fails point 2 deflated Sharpe; 3 overfitting; 4 holdout; 5 costs and delay
- Full sample from 2020-01-01: CAGR 4.1% against 3.0% for `tbill`; Sharpe 3.61 (95% interval 1.43 to 5.85) against 26.98
- Daily lead over the benchmark: p = 0.24
- Doubled costs: Sharpe -0.49; one more day of delay: 2.14
- Sum of daily contributions: price 1%, funding 60%, fee -17%, slippage -15%
- Turnover 33 times a year, mean exposure 103%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 4.66, CAGR 5.6%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| hurdle 0.0, top 10 | 7.1% | 5.43 | 4% | 31 |
| hurdle 0.05, top 10 | 6.3% | 4.81 | 6% | 35 |
| hurdle 0.1, top 10 | 6.6% | 5.22 | 3% | 26 |

By year, benchmark in brackets: 2020 10% (0%) | 2021 24% (0%) | 2022 -3% (2%) | 2023 1% (5%) | 2024 5% (5%) | 2025 -3% (4%) | 2026 -3% (4%)

## S05 Buy when funding is depressed

- Rule: Hold BTC and ETH half each while the 7-day mean funding is below its own q-quantile of the last 365 days, cash otherwise.
- Would be false if: Sharpe not above holding BTC and ETH.
- Verdict: **rejected**, fails point 1 development; 2 deflated Sharpe; 3 overfitting; 5 costs and delay
- Full sample from 2021-01-01: CAGR 3.5% against 13.5% for `btc_eth_hold`; Sharpe 0.27 (95% interval -0.28 to 0.90) against 0.52
- Daily lead over the benchmark: p = 0.26
- Doubled costs: Sharpe 0.20; one more day of delay: 0.26
- Sum of daily contributions: price 64%, fee -8%, slippage -4%
- Turnover 14 times a year, mean exposure 24%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe -0.54, CAGR -27.2%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| q 0.2 | 3.7% | 0.27 | 30% | 13 |
| q 0.5 | -4.4% | 0.16 | 76% | 16 |

By year, benchmark in brackets: 2021 26% (196%) | 2022 -19% (-65%) | 2023 10% (122%) | 2024 3% (83%) | 2025 -3% (-7%) | 2026 10% (-45%)

## S06 Volatility-managed BTC

- Rule: Hold BTC at min(1, target / realised volatility of the last n days).
- Would be false if: Sharpe not above plain BTC (the critique of Cederburg et al.).
- Verdict: **rejected**, fails point 2 deflated Sharpe; 3 overfitting; 4 holdout; 5 costs and delay
- Full sample from 2018-01-01: CAGR 14.9% against 15.6% for `btc_hold`; Sharpe 0.54 (95% interval -0.20 to 1.42) against 0.55
- Daily lead over the benchmark: p = 0.19
- Doubled costs: Sharpe 0.52; one more day of delay: 0.54
- Sum of daily contributions: price 217%, fee -5%, slippage -3%
- Turnover 6 times a year, mean exposure 74%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 1.17, CAGR 52.0%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| n 10, target 0.4 | 29.4% | 0.79 | 66% | 15 |
| n 10, target 0.6 | 33.3% | 0.79 | 74% | 9 |
| n 30, target 0.4 | 31.5% | 0.85 | 65% | 6 |
| n 30, target 0.6 | 34.1% | 0.80 | 74% | 4 |

By year, benchmark in brackets: 2018 -52% (-72%) | 2019 90% (94%) | 2020 161% (302%) | 2021 31% (60%) | 2022 -53% (-64%) | 2023 128% (156%) | 2024 107% (121%) | 2025 -10% (-6%) | 2026 -43% (-44%)

## S07 BTC against ETH ratio reversion

- Rule: Trade the log price ratio with perpetuals when its z-score over n days passes 2, close at 0; half the book on each leg.
- Would be false if: The ratio trends; losses in trends exceed the gains.
- Verdict: **rejected**, fails point 2 deflated Sharpe; 4 holdout
- Full sample from 2020-01-01: CAGR 4.7% against 0.0% for `cash`; Sharpe 0.31 (95% interval -0.32 to 0.91) against 0.00
- Daily lead over the benchmark: p = 0.41
- Doubled costs: Sharpe 0.28; one more day of delay: 0.34
- Sum of daily contributions: price 53%, funding 4%, fee -3%, slippage -3%
- Turnover 8 times a year, mean exposure 57%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 0.55, CAGR 11.4%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| n 30 | -4.9% | 0.01 | 64% | 19 |
| n 60 | 4.0% | 0.28 | 42% | 11 |
| n 90 | 9.4% | 0.48 | 38% | 9 |

By year, benchmark in brackets: 2020 2% (0%) | 2021 21% (0%) | 2022 13% (0%) | 2023 -2% (0%) | 2024 15% (0%) | 2025 -15% (0%) | 2026 4% (0%)

## S08 Trend with a macro filter

- Rule: S01 rule (n 50, top 10) held only while the broad dollar index, as published 7 days earlier, is below its 50-day average.
- Would be false if: No better than the same trend rule without the filter.
- Verdict: **rejected**, fails point 1 development; 2 deflated Sharpe; 4 holdout; 5 costs and delay
- Full sample from 2018-01-01: CAGR 16.6% against 26.8% for `S01:n=50,top=10`; Sharpe 0.62 (95% interval -0.07 to 1.20) against 0.75
- Daily lead over the benchmark: p = 0.21
- Doubled costs: Sharpe 0.50; one more day of delay: 0.69
- Sum of daily contributions: price 228%, fee -19%, slippage -17%
- Turnover 21 times a year, mean exposure 25%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 0.94, CAGR 33.4%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| series USDBROAD | 22.5% | 0.74 | 47% | 21 |

By year, benchmark in brackets: 2018 1% (-26%) | 2019 -3% (45%) | 2020 215% (125%) | 2021 82% (282%) | 2022 -27% (-46%) | 2023 17% (71%) | 2024 -14% (25%) | 2025 -12% (-10%) | 2026 9% (-11%)

## S09 Turn of the month in BTC

- Rule: Hold BTC from k days before the month ends to k days after it starts, cash otherwise.
- Would be false if: Sharpe not above BTC.
- Verdict: **rejected**, fails point 1 development; 2 deflated Sharpe; 3 overfitting; 4 holdout; 5 costs and delay
- Full sample from 2018-01-01: CAGR 7.4% against 15.6% for `btc_hold`; Sharpe 0.39 (95% interval -0.28 to 0.96) against 0.55
- Daily lead over the benchmark: p = 0.21
- Doubled costs: Sharpe 0.27; one more day of delay: 0.23
- Sum of daily contributions: price 138%, fee -22%, slippage -11%
- Turnover 24 times a year, mean exposure 26%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 0.71, CAGR 14.8%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| k 2 | 9.2% | 0.51 | 37% | 24 |
| k 4 | 19.3% | 0.71 | 32% | 24 |

By year, benchmark in brackets: 2018 -9% (-72%) | 2019 13% (94%) | 2020 46% (302%) | 2021 39% (60%) | 2022 27% (-64%) | 2023 22% (156%) | 2024 7% (121%) | 2025 -17% (-6%) | 2026 -33% (-44%)

## S10 Low volatility coins, long only

- Rule: Every 30 days hold the calmest fifth of the top 30 coins by 60-day volatility, equal weight.
- Would be false if: No gain over the equal-weight universe after costs.
- Verdict: **rejected**, fails point 2 deflated Sharpe; 4 holdout
- Full sample from 2018-01-01: CAGR 20.8% against -21.0% for `universe_hold`; Sharpe 0.63 (95% interval -0.04 to 1.34) against 0.17
- Daily lead over the benchmark: p = 0.01
- Doubled costs: Sharpe 0.61; one more day of delay: 0.61
- Sum of daily contributions: price 424%, fee -7%, slippage -9%
- Turnover 7 times a year, mean exposure 100%
- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe 1.26, CAGR 93.9%

| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |
|---|---|---|---|---|
| n 60, top 30 | 43.4% | 0.86 | 80% | 8 |

By year, benchmark in brackets: 2018 -51% (-81%) | 2019 -7% (0%) | 2020 269% (143%) | 2021 325% (259%) | 2022 -56% (-85%) | 2023 93% (97%) | 2024 107% (13%) | 2025 -20% (-59%) | 2026 -45% (-46%)

## Limits

- One exchange, daily closes, no order book: capacity and intraday risk are not measured. Slippage is an assumption.
- Funding of a day is applied to the notional at the previous close, not to the mark price of each settlement, and a missing rate counts as zero.
- The carry test has no margin calls or exchange failure. A real carry book can be liquidated on one leg.
- The ideas come from papers whose authors saw most of these years. Only forward paper trading is free of that.

Data fingerprint: `b8664161e67bbd8a`. Statistics derived from Binance market data (data.binance.vision, CC BY-NC-SA 4.0), the US Treasury and the Federal Reserve Board. This folder is shared under the same licence, for non-commercial use. Not investment advice.
