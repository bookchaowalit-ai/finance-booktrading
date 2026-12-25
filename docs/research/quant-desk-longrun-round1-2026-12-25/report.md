# Long-run round LR1: 0 of 11 families meet the gate

Data vintage 2026-10-e69bc2cbb657. All returns are net of costs and fees. A backtest is not a forecast, and nothing
here is a recommendation. Rules, costs and gate: `strategy/research/desk/longrun/registry/PREREGISTRATION.md`.

## Verdicts

Alpha and t are against the family's benchmark. Post is after the sample of the paper.

| Family (variant) | Verdict | Sharpe / benchmark | Alpha a year | Post Sharpe / benchmark | Post alpha | Failed points |
|---|---|---|---|---|---|---|
| L01 Trend filter on the US market (n 12) | rejected | 0.47 / 0.44 | 2.2 % (t 1.9) | 0.68 / 0.65 | 2.5 % (t 1.2) | evidence, stress, stability |
| L02 Time-series momentum on the US market (k 12) | rejected | 0.50 / 0.44 | 2.5 % (t 2.3) | 0.68 / 0.86 | -0.9 % (t -0.6) | evidence, post_sample, stress, overfitting, stability |
| L03 Volatility-managed market, no leverage (p 1) | rejected | 0.45 / 0.44 | 0.7 % (t 1.2) | 0.79 / 0.81 | 0.5 % (t 0.4) | evidence, post_sample, stress, overfitting, stability |
| L04 Industry momentum, long only (k 12) | rejected | 0.48 / 0.42 | 2.0 % (t 2.3) | 0.63 / 0.54 | 3.4 % (t 2.0) | evidence, stress, stability |
| L05 Dual momentum, US, developed ex US and Treasuries (k 6) | rejected | 0.60 / 0.49 | 3.7 % (t 1.7) | 0.27 / 0.62 | -2.7 % (t -1.1) | evidence, post_sample, stress, overfitting |
| L06 Inverse-volatility stocks and bonds, no leverage (n 36) | rejected | 0.41 / 0.46 | 0.0 % (t 0.0) | 0.63 / 0.83 | -0.7 % (t -0.6) | evidence, post_sample, stress, stability |
| L07 Out of the market from May to October (single) | rejected | 0.36 / 0.44 | 0.9 % (t 1.1) | 0.49 / 0.55 | 1.1 % (t 0.8) | development, evidence, post_sample, stress, stability |
| L08 Turn of the month in the US market (single) | rejected | -1.27 / 0.44 | -10.8 % (t -11.5) | -0.10 / 0.58 | -2.4 % (t -2.3) | development, evidence, post_sample, stress, stability |
| L09 Value stocks, long only (size small) | rejected | 0.44 / 0.44 | 1.9 % (t 1.3) | 0.57 / 0.60 | 1.9 % (t 0.7) | evidence, post_sample, stress, overfitting |
| L10 Low-variance stocks, long only (single) | rejected | 0.34 / 0.46 | -0.8 % (t -0.9) | 0.64 / 0.54 | 2.1 % (t 2.2) | development, evidence, stress, stability |
| L11 Momentum stocks, long only (size big) | rejected | 0.28 / 0.44 | -2.3 % (t -3.6) | 0.54 / 0.58 | 0.1 % (t 0.1) | development, evidence, post_sample, stress, stability |

## Stress, overfitting and stability

| Family | Sharpe, double costs | Sharpe, one period late | PBO | Ten-year blocks won |
|---|---|---|---|---|
| L01 | 0.40 (t 1.0) | 0.42 (t 1.3) | 0.28 | 4 of 9 |
| L02 | 0.45 (t 1.7) | 0.40 (t 1.1) | 0.31 | 4 of 9 |
| L03 | 0.40 (t -0.0) | 0.42 (t 0.4) | 0.53 | 2 of 9 |
| L04 | 0.29 (t -1.7) | 0.46 (t 2.0) | 0.00 | 4 of 9 |
| L05 | 0.51 (t 1.2) | 0.62 (t 1.9) | 0.96 | 2 of 3 |
| L06 | 0.39 (t -0.3) | 0.41 (t -0.0) | one variant | 3 of 6 |
| L07 | 0.25 (t -0.4) | 0.27 (t -0.3) | one variant | 5 of 9 |
| L08 | -2.90 (t -14.6) | -1.27 (t -11.5) | one variant | 0 of 9 |
| L09 | 0.40 (t 0.4) | 0.44 (t 1.3) | 0.66 | 7 of 9 |
| L10 | 0.10 (t -3.5) | 0.34 (t -0.9) | one variant | 2 of 6 |
| L11 | -0.02 (t -9.8) | 0.28 (t -3.6) | 0.01 | 1 of 9 |

## Return, risk and cost

Full sample, chosen variant, benchmark after the slash.

| Family | Growth a year | Volatility | Worst fall | Months under water | Chance of a 30 % fall in 10 years | Invested | Traded a year | Trading cost a year |
|---|---|---|---|---|---|---|---|---|
| L01 | 8.7 % / 10.0 % | 12.6 % / 18.4 % | 49 % / 84 % | 102 / 184 | 23 % / 58 % | 73 % | 1.3 | 0.90 % |
| L02 | 9.1 % / 10.0 % | 12.6 % / 18.4 % | 47 % / 84 % | 98 / 184 | 19 % / 58 % | 71 % | 0.9 | 0.60 % |
| L03 | 8.8 % / 10.0 % | 13.3 % / 18.4 % | 57 % / 84 % | 87 / 184 | 30 % / 58 % | 85 % | 1.2 | 0.66 % |
| L04 | 11.2 % / 10.0 % | 19.7 % / 19.4 % | 84 % / 84 % | 194 / 176 | 66 % / 61 % | 100 % | 5.3 | 3.24 % |
| L05 | 9.4 % / 9.0 % | 12.1 % / 14.6 % | 28 % / 53 % | 38 / 65 | 10 % / 46 % | 100 % | 5.4 | 0.92 % |
| L06 | 7.5 % / 8.9 % | 7.8 % / 10.2 % | 19 % / 31 % | 38 / 41 | 0 % / 7 % | 100 % | 0.3 | 0.12 % |
| L07 | 7.1 % / 10.0 % | 12.2 % / 18.4 % | 63 % / 84 % | 284 / 184 | 24 % / 58 % | 50 % | 2.0 | 1.29 % |
| L08 | -6.4 % / 10.0 % | 7.6 % / 18.4 % | 100 % / 84 % | 1186 / 184 | 89 % / 58 % | 18 % | 24.0 | 15.33 % |
| L09 | 12.7 % / 10.0 % | 28.0 % / 18.4 % | 89 % / 84 % | 92 / 184 | 82 % / 58 % | 100 % | 0.7 | 0.91 % |
| L10 | 8.0 % / 10.7 % | 12.2 % / 15.4 % | 48 % / 50 % | 97 / 73 | 28 % / 44 % | 100 % | 5.9 | 2.56 % |
| L11 | 7.0 % / 10.0 % | 18.9 % / 18.4 % | 82 % / 84 % | 300 / 184 | 75 % / 58 % | 100 % | 8.3 | 5.30 % |

## Every variant on the development part

| Family | Net Sharpe by variant |
|---|---|
| L01 | n 6: 0.31, n 10: 0.40, n 12: 0.43 |
| L02 | k 3: 0.20, k 6: 0.33, k 12: 0.46 |
| L03 | p 1: 0.42, p 2: 0.40 |
| L04 | k 1: -0.16, k 6: 0.22, k 12: 0.41 |
| L05 | k 6: 0.80, k 12: 0.80 |
| L06 | n 36: 0.35 |
| L07 | single: 0.32 |
| L08 | single: -2.17 |
| L09 | size small: 0.41, size big: 0.39 |
| L10 | single: 0.14 |
| L11 | size big: 0.17, size small: 0.03 |

## How far the gate can be trusted

200 shuffled worlds in which no rule has an edge, then a known edge added to every strategy. In 0.0 % of the worlds at least one family passed falsely.

| Family | edge 0 % | edge 1 % | edge 2 % | edge 3 % | edge 4 % |
|---|---|---|---|---|---|
| L01 | 0 % | 0 % | 0 % | 2 % | 9 % |
| L02 | 0 % | 0 % | 1 % | 6 % | 16 % |
| L03 | 0 % | 0 % | 0 % | 0 % | 8 % |
| L04 | 0 % | 0 % | 0 % | 0 % | 0 % |
| L05 | 0 % | 0 % | 1 % | 8 % | 20 % |
| L06 | 0 % | 2 % | 100 % | 100 % | 100 % |
| L07 | 0 % | 0 % | 0 % | 4 % | 26 % |
| L08 | 0 % | 0 % | 0 % | 0 % | 0 % |
| L09 | 0 % | 0 % | 0 % | 0 % | 25 % |
| L10 | 0 % | 0 % | 0 % | 0 % | 0 % |
| L11 | 0 % | 0 % | 0 % | 0 % | 0 % |

Read it as: with a true edge of that size a year, the gate would have found it this often.

## Information only

Choosing the variant again each January on the past (walk-forward):

| Family | Sharpe / benchmark | Alpha a year |
|---|---|---|
| L01 | 0.49 / 0.55 | 0.9 % (t 0.9) |
| L02 | 0.51 / 0.55 | 1.1 % (t 1.2) |
| L03 | 0.49 / 0.55 | -0.3 % (t -0.6) |
| L04 | 0.58 / 0.53 | 2.0 % (t 2.2) |
| L05 | 0.57 / 0.54 | 2.8 % (t 1.0) |
| L09 | 0.58 / 0.55 | 2.5 % (t 1.6) |
| L11 | 0.36 / 0.55 | -2.5 % (t -3.9) |

If trading and holding were free:

| Family | Sharpe / benchmark | Alpha a year |
|---|---|---|
| L01 | 0.55 / 0.44 | 3.2 % (t 2.8) |
| L02 | 0.55 / 0.44 | 3.1 % (t 2.9) |
| L03 | 0.51 / 0.44 | 1.3 % (t 2.4) |
| L04 | 0.66 / 0.45 | 5.1 % (t 6.2) |
| L05 | 0.68 / 0.50 | 4.6 % (t 2.1) |
| L06 | 0.44 / 0.47 | 0.1 % (t 0.2) |
| L07 | 0.47 / 0.44 | 2.2 % (t 2.7) |
| L08 | 0.81 / 0.44 | 4.6 % (t 7.5) |
| L09 | 0.49 / 0.44 | 3.0 % (t 2.0) |
| L10 | 0.57 / 0.46 | 2.1 % (t 2.6) |
| L11 | 0.58 / 0.44 | 3.3 % (t 5.2) |

Asked after the first result: the trend rules against a constant share of the market with the same volatility.

| Family | Share | Growth a year | Worst fall | Worst fall, post | Chance of a 30 % fall in 10 years |
|---|---|---|---|---|---|
| L01 | 68 % | 8.7 % / 8.2 % | 49 % / 69 % | 18 % / 37 % | 23 % / 35 % |
| L02 | 68 % | 9.1 % / 8.2 % | 47 % / 69 % | 24 % / 17 % | 19 % / 34 % |

The timing rules on markets they were not chosen on:

| Market | Rule | Sharpe / holding it | Alpha a year |
|---|---|---|---|
| DEVX | sma 10 | 0.37 / 0.33 | 1.5 % (t 1.0) |
| DEVX | tsmom 12 | 0.37 / 0.33 | 1.6 % (t 1.2) |
| EM | sma 10 | 0.53 / 0.35 | 4.1 % (t 2.4) |
| EM | tsmom 12 | 0.37 / 0.35 | 1.8 % (t 1.1) |

Correlation of what the benchmark does not explain with known factors:

| Family | SMB | HML | RMW | CMA | UMD |
|---|---|---|---|---|---|
| L01 | 0.06 | -0.08 | -0.04 | -0.04 | 0.43 |
| L02 | 0.10 | -0.05 | -0.08 | -0.05 | 0.50 |
| L03 | 0.07 | -0.05 | 0.07 | -0.04 | 0.31 |
| L04 | 0.08 | -0.18 | -0.13 | -0.09 | 0.64 |
| L05 | 0.06 | 0.04 | 0.11 | -0.03 | 0.20 |
| L06 | -0.21 | -0.01 | 0.18 | 0.10 | 0.17 |
| L07 | 0.07 | 0.04 | -0.01 | -0.08 | 0.06 |
| L08 | 0.06 | -0.00 | -0.04 | -0.01 | -0.00 |
| L09 | 0.67 | 0.61 | -0.09 | 0.46 | -0.29 |
| L10 | -0.30 | 0.35 | 0.46 | 0.34 | 0.01 |
| L11 | 0.01 | -0.23 | 0.01 | -0.16 | 0.79 |

US market since 2000-02: 8.6 % a year in dollars, 8.2 % in baht; volatility 15.6 % and 14.9 %; worst fall 50 % and 48 %.

## Risk models

One-day value at risk of the US market, 1930-01 to 2026-10. Lowest quantile loss at 99 %: `fhs`.

| Model | Level | Breach rate (expected) | Quantile loss, bp | Breach the day after one | 1929-32 | 1987 | 2008-09 | 2020 |
|---|---|---|---|---|---|---|---|---|
| hs500 | 95 % | 5.39 % (5 %) | 11.92 | 16 % | 102 (60) | 28 (13) | 52 (25) | 22 (13) |
| hs500 | 99 % | 1.42 % (1 %) | 3.99 | 9 % | 27 (12) | 10 (3) | 22 (5) | 11 (3) |
| ewma_n | 95 % | 5.55 % (5 %) | 11.08 | 11 % | 73 (60) | 14 (13) | 34 (25) | 16 (13) |
| ewma_n | 99 % | 2.12 % (1 %) | 3.54 | 6 % | 27 (12) | 6 (3) | 8 (5) | 12 (3) |
| ewma_cf | 95 % | 5.08 % (5 %) | 11.09 | 10 % | 67 (60) | 13 (13) | 30 (25) | 14 (13) |
| ewma_cf | 99 % | 0.82 % (1 %) | 3.68 | 3 % | 15 (12) | 3 (3) | 1 (5) | 2 (3) |
| fhs | 95 % | 5.16 % (5 %) | 11.17 | 10 % | 54 (60) | 17 (13) | 21 (25) | 15 (13) |
| fhs | 99 % | 1.17 % (1 %) | 3.41 | 4 % | 12 (12) | 3 (3) | 3 (5) | 4 (3) |

## Data quality

- ok: calendar has no missing or repeated month (1926-07 to 2026-10, 1204 months)
- ok: no hole inside a series (40 series)
- ok: every series reaches the last month (2026-10)
- ok: returns between -90 % and +200 % (all)
- ok: daily market returns compound to the monthly one (largest gap 0.40% in 1931-09, median 0.038%)
- ok: at least 15 trading days in a month (all)
- note: industries with at least 5 firms (IND_Beer 3, IND_Books 2, IND_Coal 3, IND_Other 4, IND_Servs 3, IND_Smoke 3, IND_Telcm 4, IND_Whlsl 2)
- ok: Treasury return is plausible (3 % to 10 % a year) (5.80% a year over 777 months)
