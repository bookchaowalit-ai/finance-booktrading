# Quant desk round 2 (2026-12-25): two rules, forward only

**There is no verdict yet.** `S11` (BTC and ETH funding carry with a wide band) and `S12` (trend filter on the calmest
coins) have the status `forward`. Their books `S11-A` and `S12-A` start on 2026-12-26. The rules and the judgement are
in `strategy/research/desk/registry/PREREGISTRATION.md`, round 2.

- `report.md`, `report.json`: written by `strategy/research/desk/round2.py`. Not edited by hand.
- `kill-switch-drill.json`: written by `drill.py`, all twelve books run through 2021-11-10 to 2022-12-31.

Order of events, visible in the git history: the round 2 section alone, then the code with its tests and readings, then
the first run (these files). No rule changed after a number was seen.

## Past data, as information

Both ideas come from the results of round 1 on the same days. These numbers cannot confirm them. They are published
because they were computed, and they count: the desk is now at 43 trials, up from 41.

- **`S11` traded less, as intended, and still lost to the bill lately.** Turnover is 3 times a year against 33 for
  `S04`. It made 8.0 % a year since 2020 against 3.0 % for the bill, but most of that is 2020 and 2021. In 2025 and
  2026 it made 1.5 % a year against 4.1 %. By its own "false if" line it would fail on those two years.
- **The deflated Sharpe of `S11` (1.000) is not a pass.** It asks whether the Sharpe is above the best one
  expected from 43 trials without skill. A hedged book has a tiny daily variation, so its Sharpe is very high even when
  it earns less than a bill. The question for carry is the bill. Margin calls and exchange failure, the
  real risks of this trade, are not in the numbers.
- **`S12` is hardly different from the plain trend rule.** Sharpe 0.79 against 0.74, maximum drawdown 58 % against 62 %,
  daily lead p = 0.76. In 2025 and 2026 it lost slightly more than the rule without the filter.

## Checks

- The benchmark of `S12` is the rule of `S01-A`. It gives the same 26.3 % a year and Sharpe 0.74 as in round 1, on
  data with the same fingerprint.
- `daily.py` was run on a copy of the desk's data for 2026-12-24: twelve books, every ledger reconciles. No book had a
  forward day yet. So it was run again on a scratch ledger with every start moved to 2026-11-25: 29 days, twelve
  ledgers reconcile, and a second run changes nothing. `S11` held nothing in those days, because funding was too low.
- In the crash drill all twelve books reconcile, `S11` with open positions.

## Licence of this folder

Statistics derived from Binance market data (data.binance.vision, CC BY-NC-SA 4.0), the US Treasury and the Federal
Reserve Board. This folder is shared under CC BY-NC-SA 4.0, for non-commercial use, unlike the code of the repository.
Not investment advice.
