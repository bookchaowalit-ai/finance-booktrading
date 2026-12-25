# Pre-registration, long-run round 1 (2026-12-25)

Written and committed **before** any strategy result was computed on this data. The commit that adds this file holds
no code and no result. Changing a rule after a result is a new strategy id and a new trial, never an edit here.

**Question.** Eleven of the best known investment rules in the academic record: which of them still beat simply
holding the same assets, after costs, in the years *after* the paper's own sample?

## Data and split

- Monthly returns 1926-07 to 2026-10 from the Kenneth French data library (CRSP: delisted firms are included), daily
  US market returns from the same source, 10-year Treasury yields from the Federal Reserve Board (H.15) since 1962.
- Each family has its own split: **development** is up to the end of the sample its paper used (or the nearest safe
  date), **post-sample** is everything after. The authors could not have fitted their rule to post-sample months.
- Post-sample is not virgin. Later papers, and whoever wrote this file, know roughly how these rules did after 2008.
  Choosing famous rules is itself a selection. Only months after 2026-12 (forward book) are free of both problems.

## Timing

A weight for month t uses data up to the end of month t-1. The stress adds one full month of delay. The forward book
has two more months of delay, because the source publishes about two months late.

## Costs

- One-way cost per traded amount, whole market: 1.00 % before 1976, 0.60 % 1976 to 1990, 0.35 % 1991 to 2000, 0.10 %
  from 2001. Jones (2002) reports at least 1.00 % for 1953 to 1975, below 0.50 % since 1991, 0.84 % on average for
  1925 to 2000. Small-cap portfolios pay double.
- Turnover inside a stock portfolio (traded amount is twice this, a sale and a purchase), per month: value 2.91 %,
  low variance 24.6 %, momentum 34.5 %. Source: Novy-Marx and Velikov (2016), value, idiosyncratic volatility and
  momentum rows. Their portfolios are deciles, ours are wider, so this is on the high side.
- Yearly holding fee: market 0.05 %, developed ex US 0.10 %, Treasury 0.10 %, industry 0.40 %, style 0.30 %.
- Benchmarks pay the same costs. Taxes are left out; they hurt rules that trade more.
- No short selling and no leverage anywhere: weights are between 0 and 1 and the rest sits in Treasury bills.

## Families, 21 variants

See `strategies.json`. The variant with the highest net development Sharpe is taken forward, the others are never
shown post-sample.

## Gate

A family is `candidate` only if its chosen variant meets **all** of these, otherwise `rejected`:

1. **Development:** net Sharpe above the benchmark's.
2. **Evidence:** full-sample alpha against the benchmark with a Newey-West t (12 lags) of at least 3.0, the hurdle of
   Harvey, Liu and Zhu (2016) for a world in which many rules have been tried.
3. **Post-sample:** net Sharpe above the benchmark's and alpha above zero.
4. **Stress:** with doubled costs, and with one more month of delay, the full-sample Sharpe is above the benchmark's
   and alpha t is at least 2.0. The benchmark keeps its normal costs and timing.
5. **Overfitting:** PBO (CSCV, 10 blocks, development part) at most 0.30. Skipped and marked for single variants.
6. **Stability:** Sharpe above the benchmark's in at least 60 % of the full ten-year blocks counted from the first month.

`candidate` means worth following forward. It is not `validated` and it is not a recommendation. All families, passed or
not, enter the forward book: a rejected rule that does well forward is as informative as a candidate that does not.

## Calibration of the gate (run before the real data)

The gate is run on worlds in which no rule can work: months are shuffled within the spans 1926-1961, 1962-1990 and
1990-2026 and days within each month, industries get the same mean, and style portfolios have their alpha removed. This
gives the rate of false passes. Then a known edge of 1 to 4 % a year is added to see how large an edge the gate can find.
**The gate is not changed after this**, whatever comes out; the result is printed next to the verdicts.

## Risk models

One-day value at risk of the US market, 1930 to 2026-10, at 95 % and 99 %, each forecast from earlier days only:

- `hs500` empirical quantile of the last 500 days
- `ewma_n` EWMA volatility (0.94) and the normal quantile
- `ewma_cf` the same with the Cornish-Fisher quantile from the last 500 standardised days
- `fhs` filtered historical simulation: empirical quantile of the last 500 days divided by their EWMA volatility

Winner: lowest mean quantile loss at 99 %. Also reported: breach rate, Kupiec and Christoffersen tests, breaches in
1929-32, 1987, 2008-09 and 2020. With 24,000 days those tests reject small errors, so the breach rate is what to read.

## Information only, no part of the gate

Walk-forward choice of variant; the timing rules on developed ex US and emerging markets; correlation with the five
Fama-French factors and momentum; chance of a 30 % drawdown within ten years (stationary bootstrap, 12-month blocks);
the market in baht since 2000.

## After the first run (2026-12-25)

The first run (`d661038`) was reviewed by a second model. These defects were fixed before the second run. No rule,
variant, split or point of the gate was changed.

- L08 paid two trades in its first month instead of three.
- "Doubled costs" doubled the trading cost but not the yearly holding fee listed under Costs. Now both.
- Calibration: the planted edge was added after the variant had been chosen. It is now there before.
- Walk-forward (information): the book did not pay for switching variants, and L05 switched in July instead of January.
- Risk models: the crisis table left out 1929 and the rest of 1987. The baht line had a Sharpe ratio against dollar bills.
- Data: a month with fewer than 15 trading days now stops the run, and a changed Federal Reserve rate makes a new vintage.
- Forward book: the delay of two extra months is enforced, scores are written down once with their vintage, and a lost
  end of the journal is noticed.

Known and left as registered:

- PBO splits the months into ten equal blocks and drops the few that do not fit. With uneven blocks that use all months
  L02 would be at 0.29 instead of 0.31 and meet point 5. It fails four other points.
- L09 and L11 use breakpoints of NYSE stocks over all sizes, as the source builds them, not 30 % inside each size group.
- L10 and L11 follow portfolios whose stocks the source picks again at each month end from data up to that day. That is no
  look into the future, but the delay stress and the forward delay reach only the weight, which never changes.
- L08 takes its two trades a month off in one step (2.00 % instead of 1.99 % before 1976).
