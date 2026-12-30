# Long-run desk round LR1 (2026-12-25)

- `report.md`, `report.json`: written by `lr_round.py` and `lr_report.py`. Not edited by hand.
- `calibration.json`: the gate on 200 worlds without any edge (`lr_calibrate.py`). `risk.json`: `lr_risk.py`.

Order of events, visible in the git history: rules and gate `dfbd12b`, code and tests `2ef0345`, calibration and risk
models `860bdef`, first run `d661038`, defects found in review and fixed `31343e6`, second run (these files). No rule,
variant, split or gate changed after a result was seen. The fixes are listed at the end of `PREREGISTRATION.md`. The
second run chose the same variant in every family and failed the same points.

## What it says

**None of the eleven families passed.** Read "rejected" as "not proven after costs", not as "proven useless": the
gate passed nothing in 200 worlds without an edge, but it would also miss most true edges of 4 % a year
before costs. A century of one market is less evidence than it sounds.

1. **Most published rules got weaker after their own sample.** The lead in Sharpe over the benchmark shrank in 6 of 11
   families. Dual momentum went from 0.80 to 0.27, against 0.62 for simply holding the two markets.
2. **Costs decide.** If trading were free, turn of the month (t 7.5), industry momentum (t 6.2) and momentum stocks (t 5.2)
   would clear the hurdle of 3. After costs none does. Industry momentum kept the best alpha after its paper (3.4 % a
   year, t 2.0) and loses it when costs double.
3. **Trend filters cut the worst fall, extra return is unproven.** 84 % for the market, 49 % and 47 % for the two rules.
   Asked after the result: a constant 68 % in the market is as volatile, and fell 69 %. After the papers' samples the
   average rule still fell less than its constant mix (18 % against 37 %), the momentum rule more (24 % against 17 %).
4. **The bell curve understates bad days.** Over 25,323 days the normal model broke its 99 % limit twice as often as it
   should. Filtered historical simulation did best. The normal and the plain historical model fail most when it matters:
   in 2008-09 and 2020 they broke that limit 20 and 33 times where 8 were expected.

## Limits

- One country that won the century (Jorion and Goetzmann 1999). The two foreign checks start in 1990 and 1991.
- Costs by era are estimates from papers. Tax is left out. Style and industry portfolios could not be bought as such for
  most of the sample.
- The delay stress does nothing for L09, L10 and L11: their weight never changes, and the source gives no late version.
- PBO is not informative when two variants are almost the same (L05).
- Post-sample months are not unseen: the rules are famous because they worked. Only the forward book is clean.
- The planted edge is counted before costs, so a rule with high turnover needs more than 4 % to pass.
- The first forward decision was written by the code of the first run. Its weights are the same under the fixed code.

## Checks

- **Independent recomputation** in pandas with its own parser, without the engine (`tests/recompute.py`): L01, L04
  and L05 agree in all months (largest difference below 1e-12).
- **Look-ahead.** For each variant the data after month i is replaced; the answer must not change. A rule that peeks one
  month ahead is caught by the same test.
- **Survivorship.** The source keeps delisted firms. Eight industries had fewer than five firms at some time.
- **Source files** were checked before the run: calendar, holes, range, daily against monthly returns.

## Forward book

All eleven chosen variants and their benchmarks are followed from 2027-01, simulated. Weights are written to a
hash-chained journal before the month starts; scores follow about two months later. At the edge of the backtest most
families need 50 to 300 years to reach a t of 2, so this book can expose a broken rule, not prove a good one.

First decision: 2027-01, written 2026-12-25T06:38:55Z from data to 2026-10, journal entry
`68459773ed941e4c8ecc15876b915807ebaeaeee8878b1323fb4ee29d3223644`.

## Licence

Statistics made from the Kenneth R. French data library (copyright Eugene F. Fama and Kenneth R. French) and from Federal
Reserve Board releases. The rows themselves are not here and may not be redistributed. Not investment advice.
