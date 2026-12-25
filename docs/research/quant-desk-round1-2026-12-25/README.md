# Quant desk round 1 (2026-12-25)

- `report.md`, `report.json`: written by `strategy/research/desk/round1.py`. Not edited by hand.
- `kill-switch-drill.json`: written by `drill.py`, the paper broker run through 2021-11-10 to 2022-12-31.

Order of events, visible in the git history: rules `00e0468`, amendment `0fb12b3`, code and readings `ba473ea`, first
run `1f6c5e6`, defects found in review and fixed `ada3232`, second run (these files). No rule, variant, split or gate
changed after a result was seen. The fixes are listed at the end of `PREREGISTRATION.md`. The second run chose the same
variant in every family, failed the same points and gave the same returns to three decimals.

## What it says

No family passed. Every one of the ten fails at least one point other than the deflated Sharpe, so no verdict rests
on that statistic alone. What is still useful:

1. **The universe changes the answer.** Holding the top 10 coins of each month, delisted ones included, lost 14 % a year
   from 2018. The earlier work on five coins that survived showed a gain. Dates and basket size also differ, so the gap
   is not a measure of survivorship bias. The trend rule beat this weak benchmark in development and not in the holdout.
2. **Carry is a cost problem.** Funding brought 60 % over the sample and trading took 32 %. In 2025 and 2026 the
   funding no longer covered the trading (33 times a year over the whole sample), and the book lost about 3 % a year while bills paid 4 %.
3. **Daily reversal is a machine for paying fees.** It turned over 238 times a year.
4. **Low-volatility coins lost less** than the universe (p = 0.01, one of ten comparisons, not corrected). They still
   lost 56 % in the holdout. That is a filter to test, not a strategy.

## Checks

- **Independent recomputation.** S01 (n 20, top 10) was computed again in pandas without the engine. All daily
  returns agree to 1e-9 except two in June 2022. After the May 2022 collapse the ticker LUNAUSDT came back for a new
  coin. The registered rule says a missing day ends an instrument, so the engine leaves it out; the check did not.
- **Look-ahead.** A test cuts the data after day t and asks every variant again: the answer must not change.
- **Positive control.** With made-up funding of 0.3 % a day the carry rule meets every point of the gate except PBO,
  which says nothing there because all three variants hold the same book. The gate is not impossible to pass.
- **Deflated Sharpe with and without carry.** The carry variants have very high daily Sharpes, which raises the bar for
  all others. This was the registered rule. Without them the best of the other nine reaches 0.06, still far from 0.95.

## Mixing the ten (information only)

Equal-risk weights from 2021 to 2024 (Ledoit-Wolf covariance, mean correlation 0.29) put 58 % in carry and 14 % in the
pair. That mix had a Sharpe of 1.38 in development and lost 16 % in the holdout (Sharpe -1.08). Diversifying across
strategies without an edge did not create one.

## Kill switch drill

Limit: 25 % below the peak. It latched in seven of ten books. Their drawdowns ended at 26 % to 39 %, not at 25 %, because
the switch reads a daily close and the book closes one day later. Without the switch the worst were 98 % (S03), 85 %
(S02) and 72 % (S10). In S05 it closed near the low: -24 % against -19 % without it. The switch limits a loss. It does
not improve a strategy.

## Licence of this folder

Statistics derived from Binance market data (data.binance.vision, CC BY-NC-SA 4.0), the US Treasury and the Federal
Reserve Board. This folder is shared under CC BY-NC-SA 4.0, for non-commercial use, unlike the code of the repository.
Not investment advice.
