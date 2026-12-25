# Pre-registration, quant desk round 1 (2026-12-25)

Written and committed **before** any result of round 1 was computed. The git history is the proof: the commit
that adds this file and `strategies.json` contains no report. Changing a rule after seeing a result means a new
strategy id and a new trial, never an edit here.

## Data split

| Part | Days (UTC) | Use |
|---|---|---|
| Development | 2018-01-01 to 2024-12-31 | choose one variant per family (highest net Sharpe) |
| Holdout | 2025-01-01 to 2026-12-24 | looked at once per family, only for the chosen variant |
| Forward | after 2026-12-24 | paper trading, the only part nobody could have seen |

The holdout is not virgin for `S01`: the 2026-12-21 work on five surviving coins already covered it. The other
ideas come from papers whose authors saw data up to about 2023. Only the forward part is free of both problems.

## Universe (all cross-section families)

- Every USDT spot pair Binance ever listed, **delisted ones included**, from the exchange's own archive listing.
- Left out: stablecoins, fiat, gold and wrapped or staked copies, leveraged tokens (UP/DOWN/BULL/BEAR).
- A run of consecutive daily bars is one instrument. A missing day ends it: a reused ticker (LUNA in May 2022) or
  a redenomination must not look like a return. A position in an instrument that ends is closed at its last
  close minus 10 %.
- Membership on a day uses only the past: at least 90 bars of history, ranked by the median daily quote volume of
  the last 30 days. It is refreshed on the first day of each month.

## Timing and costs

- Signal at a day's close, trade at the next day's close (one full day of delay).
- Spot: 10 bps fee. Perpetual: 5 bps fee. Slippage per side by the instrument's 30-day median daily volume:
  5 bps above 100 M USDT, 10 bps above 20 M, 25 bps below.
- Perpetual funding is paid or received as published. Carry capital is 1.5 times the notional (spot in full plus
  50 % margin). Cash earns nothing in the strategy; the carry hurdle is the 3-month US Treasury bill.

## Gate

A family moves to `paper` only if its chosen variant meets **all** of these. Otherwise it is `rejected`.

1. Development: net CAGR above zero and net Sharpe above the family's benchmark.
2. Deflated Sharpe probability at least 0.95 over the full sample, counting **every** variant of **every** family
   in round 1 plus the 9 trend variants tested on 2026-12-21 as trials.
3. Probability of backtest overfitting (CSCV, 10 blocks, within the family) at most 0.30. Families with a single
   variant skip this and are marked so.
4. Holdout: net return above zero and net Sharpe above the benchmark.
5. Full sample with doubled costs, and with one more day of delay: net Sharpe still above the benchmark's.

A `cash` or `tbill` benchmark has no meaningful Sharpe: there, "above the benchmark" means a higher compound
return than cash (0 %) or the Treasury bill, in the same comparison.

`paper` is not `validated`. `validated` also needs at least 56 days of forward paper trading in line with the
backtest, and the owner decides about real money (repository RUNBOOK, micro-live prerequisites).

## Amendments (all made before any result was computed)

- 2026-12-25, `S08`: the terms of FRED forbid storing its data, so the desk does not use it. The broad dollar index
  comes from the Federal Reserve Board (H.10) and the Treasury bill from the US Treasury. No source was found whose
  terms clearly allow storing the VIX, so that variant is withdrawn, not run and not counted. Round 1 has 32 variants.
- 2026-12-25, `S08`: H.10 is published weekly, so the filter reads the value of 7 days earlier. Without this the
  test would use numbers that were not public yet.
- 2026-12-25: a filter based on a single variant (`S08`, `S10`) has no within-family PBO; point 3 of the gate is
  skipped for it, as written above.

## Readings of the rules, fixed with the code and before the first run (2026-12-25)

The rules above leave some choices open. These are the ones the code makes. Where two readings were possible the
stricter one was taken.

- Every variant runs on the development part only. The holdout is computed for the chosen variant alone, so nobody
  sees a holdout number of a variant that was not chosen. PBO therefore also uses the development part.
- First day: 2018-01-01. Perpetual data starts in September 2019, so `S04` and `S07` start on 2020-01-01, and `S05`,
  which needs a year of funding history, on 2021-01-01. A benchmark always covers the same days as its strategy.
- Trials in the deflated Sharpe: the daily development Sharpe of the 32 variants and the 9 published Sharpes of
  2026-12-21. The number of days is reduced for positive autocorrelation.
- Stress (point 5): the strategy gets the doubled costs or the extra day, the benchmark keeps its normal ones.
- `S02` and `S10` count their 7 or 30 days from 2018-01-01 and let weights drift in between. Every other rule resets
  its weights each day and pays for it. `S07` trades only when it opens or closes.
- `S04` pairs a spot coin with the perpetual of the same ticker. Coins whose perpetual trades under another name
  (1000SHIB, 1000PEPE) are skipped, as are coins without seven full days of funding.
- An `error` in one family does not stop the others, but then no family gets a verdict: the number of trials is
  incomplete.
- Walk-forward (choose on all earlier days, hold the next year, 2020 to 2024) and the table of all variants are shown
  as information. They are not part of the gate.

## Corrections after the first run (2026-12-25, written before the second run)

A review of the code after the first run found defects. No rule, variant, split, cost or gate changes. The second run
replaces the numbers of the first, which stay in the git history (commit `1f6c5e6`); the results README compares them.

- **Universe of `S04`.** Perpetuals had been collected only for coins whose monthly volume ever ranked in the top 40.
  That lets later volume decide who is in the universe earlier. Now every listed perpetual of a coin in the spot
  universe is collected.
- **Hedges.** When one leg of a hedge has no price at the close where it should trade, the other leg is not held alone.
- **Errors.** A failure while judging one family now withholds the verdict of all, as the readings above say.
- **Approximation, not changed.** Funding is applied to the notional at the previous close, and a missing rate counts as
  zero. The exchange uses the mark price of each settlement.

Two more reviews found smaller defects: a pair trade could keep one perpetual leg, late funding was not fetched again
or not kept on record, a new or returning perpetual could be missed, and the replay of the ledger was only approximate.
The replay now sizes positions exactly as the paper broker does and agrees with it to about 1e-14. After each batch of
fixes the round and the crash drill were run again on the same data. Every number of the round is the same to nine
digits, so `report.json` stays the one of the second run; the drill file has the new replay gaps.

# Round 2 (2026-12-25): two rules, judged forward only

Written and committed **before** either rule existed in code and before any number of it was computed. The commit that
adds this section changes nothing else. The authors had read every result of round 1, holdout included, and both ideas
come from there. So no past day can judge them: **only days from 2026-12-26 on count**.

Data, universe, timing and costs are those of round 1. One variant per rule, so nothing is chosen on past data.

## `S11` BTC and ETH funding carry with a wide band

- **Rule.** For BTC and for ETH: open spot long and perpetual short when the mean funding of the last 30 days is above
  8 % a year; close when it is below 0 %. In between, keep what is there. Each coin gets half the capital, which is
  1/3 of equity on each leg (carry capital 1.5 times the notional).
- **Trading.** Weights drift. All legs are set back to 1/3 only when a coin opens or closes, or when the spot close of
  a held coin is 25 % or more away from its close at the last such signal. Without that reset a rally would use up the
  margin that the carry capital stands for.
- **Missing data.** Fewer than 30 full days of funding opens nothing and closes nothing. A coin without a spot or a
  perpetual price is closed.
- **Why these numbers.** A bill at 4 % on 1.5 times the notional needs 6 % funding; 2 % more pays one round trip
  (about 0.5 % of the notional) each quarter. Zero is where holding starts to cost money. They were not tuned.
- **Mechanism.** Leveraged longs pay for exposure. `S04` lost this income to turnover of 33 times a year.
- **False if.** Net return on capital is not above the 3-month Treasury bill. Benchmark: `tbill`.

## `S12` Trend filter on the calmest coins

- **Rule.** Every 30 days (counted from 2018-01-01) take the 10 calmest of the top 30 coins by 60-day volatility of
  daily log returns. Each day hold each of the ten at 1/10 while its close is above its 20-day average, cash otherwise.
  The share of a coin that stops trading stays in cash until the next selection.
- **Why these numbers.** Pool, volatility window and interval are those of `S10`; the average and the number of coins
  are those of the frozen book `S01-A`, so the filter is the only difference from it.
- **Mechanism.** Investors overpay for lottery-like coins, and those fall hardest when a trend breaks.
- **False if.** Sharpe is not above, or maximum drawdown is not below, that of the same trend rule without the filter.
  Benchmark: `S01:n=20,top=10`.

## Judgement

- Status `forward`: registered, followed by a paper book, no verdict. Books `S11-A` and `S12-A` start on 2026-12-26,
  with their first signal at the close of 2026-12-25, after this commit. Capital, kill switch and gross limit are the
  defaults of `books.json`.
- After 56 forward days there is a review. It checks that the book runs as registered. It cannot pass a rule.
- The verdict comes after 365 forward days, once. `paper` needs all of: net return above zero; the "false if" line of
  the rule not met; deflated Sharpe probability of at least 0.95 on the forward days, counting every trial of the
  desk up to then. Otherwise `rejected`. A latched kill switch means `rejected` at once.
- `validated` and real money stay as in round 1: a later step, and the owner's decision.

## Past data, as information

After the rules are in code each is run once on the days of round 1 (`S11` from 2020-01-01, `S12` from 2018-01-01, both
to 2026-12-24). The numbers are published whatever they are, with no gate and no verdict, and change neither rule. They
are two more trials: the count goes from 41 to 43, and the deflated Sharpe shown with them uses 43.

## Readings, fixed with the code and before its first run

- `S12`: when fewer than 10 coins have the 61 closes the volatility needs, each gets an equal share, as in `S01`.
- `S11`: a paper book starts flat. Between 0 % and 8 % it waits for the next crossing, whatever a run on past data
  would be holding on that day.

## Corrections after the first run (2026-12-25, before the first forward day)

A review of the code found defects. No rule, number or judgement above changes, and the past-data numbers stay the same.

- `S11` counted a day with fewer than three funding payments as a full day. It is now incomplete, as the rule says.
- After a late revision of past funding, the paper book of `S11` could lose track of a position it holds and never close
  it. It now goes on from the targets it recorded.
- The daily report shows a round 2 rule as rejected as soon as its kill switch has latched.
