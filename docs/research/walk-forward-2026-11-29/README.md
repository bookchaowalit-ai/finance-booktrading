# Walk-forward report, BTCUSDT perpetual 1h, 2026-11-29

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.

## Verdict

**FAIL: no variant shows a statistically significant edge, and none passes the risk gate.**

- `select` mode (pick on train, freeze, test out of sample): median window return -1.78%, Sharpe 0.02,
  t-test p 0.98, Sharpe 95% CI -1.19..1.22, probabilistic Sharpe vs 0 = 0.51. Gate FAIL. It picked 5x
  leverage in 18 of 33 windows; worst window -45.9%. Monte Carlo over its 398 trades: drawdown p95 99.4%,
  P(drawdown > 25%) = 100%; the observed trade sequence compounds to -76.7% (each trade measured against the equity before it).
- `fixed` mode (90 grid variants, 81 distinct OOS results counted as trials): 0 of 90 pass the gate. The best
  variant (`ema20/50-adx20`, spot-style) has p 0.15, Sharpe CI -0.12..1.90 and a deflated Sharpe
  probability of 0.28. Monte Carlo over its 298 trades: drawdown p95 43.7%, P(drawdown > 25%) = 55%.
- Buy-and-hold after costs (entry and exit) over the same windows: median window return +1.59%, Sharpe 0.65, p 0.29.
- Tail risk (990 full UTC days over the 33 windows; the first day is measured from the starting equity):
  the train-selected rule has VaR 95% 9.24%, CVaR 95% 14.08%, VaR 99% 15.95%, worst day -26.1%, and an 86%
  risk of ruin (equity below half the start in the bootstrap). Buy-and-hold (after the exit fee and
  slippage): VaR 95% 3.61%, CVaR 95% 5.19%. The best fixed variant: VaR 95% 1.84%, CVaR 95% 2.99%, risk of
  ruin 0.6%.
- Stress (last OOS window, shock while holding a position): the best fixed variant (spot-style) loses
  16.7% in a -20% crash and 31.4% in a -35% crash. Every 5x futures variant is liquidated once (about -100%, fees take it slightly below) in all
  three crash scenarios; 36 of 90 variants liquidate in at least one scenario.
- By market regime (causal 30-day label; windows: bull 7, range 23, bear 2, crash 1): the best fixed
  variant (spot-style) makes +9.76% per bull window and about 0% (-0.02%) in range windows, which are 70% of
  the sample; in the one crash window it loses 8.43% against 28.04% for buy-and-hold. The train-selected rule
  loses 5.25% per range window on average (worst -45.9%). Two bear and one crash window are too few to judge
  those regimes.
- Expectancy and attribution (closed trades, net of every cost; 1R = average net loss, since the strategy has
  no stop-loss): the train-selected rule's 398 trades have expectancy about 0R (1.16 per trade) because
  costs take 98% of gross profit (gross 20,842; slippage 5,578, fees 13,944, funding 859; net 461). Its
  short trades lose 15,954 and signal-flip exits lose 27,588; the 5x variants it picked lose most. The best
  fixed variant (spot-style) earns +0.20R per trade (net 6,837 after 4,242 of costs, 38% of gross), still
  below buy-and-hold's 9,347 over the same windows.
- Lag-1 autocorrelation between windows is slightly negative for these rows, so the corrected and plain
  p-values are equal here.

**Prices are perpetual, not spot.** Every row, including the `spot` variants and the buy-and-hold baseline,
runs on Binance USDⓈ-M perpetual bars. "spot" means unlevered, long-only, no funding, simulated on
perpetual prices; the "must beat spot" gate compares against that simulation, not against real spot
prices. The spot–perp basis is not modelled.

The EMA/ADX research strategy is not cleared for leverage or real money. This says nothing about the grid
bots, which this tool does not test.

## Data and settings

- Source: Binance USDⓈ-M public klines and funding (`data.py --fetch`, no credentials).
- Range: 2023-11-01 00:00 to 2026-10-31 23:00 UTC, 26,304 hourly bars, 3,288 funding events.
- SHA-256: bars `a74dc995e8e9d716bd88722cda62d5d36e2873367673fa02f83264decfe50bda`,
  funding `59316e72a974bb201910857794588ba1bb182a43e53bfd883241fdac2db54651` (CSV not committed).
- Windows: train 2,160 / test 720 / step 720 bars (90 / 30 / 30 days), 33 non-overlapping OOS windows.
- Tail risk: daily returns are the last equity of each UTC day; VaR/CVaR use the 95th/99th lower quantile.
  Stress scenarios: crash -20% and -35% (permanent), flash -30% for 24 bars, pump +30%, shocked inside one bar
  so liquidations see the low; risk of ruin floor = 50% of the start.
- Monte Carlo: 1,000 bootstrap paths of net closed-trade returns (after fees and funding, as a fraction of
  the window's starting equity), seed 0, drawdown limit = the gate's 25%.
- Costs: taker 5 bps, slippage 2 bps, funding from the fetched series.
- Gate: max drawdown 25%, Sharpe >= 0, profitable windows >= 40%, must beat spot. Significance gate options
  were off; the significance columns are reported only.
- Code: `strategy/research/walk_forward.py`, `significance.py`, `monte_carlo.py` and `risk_metrics.py`
  (rerun 2026-11-29 with tail risk; the commit that changed these files is in the git log).

## Reproduce

```bash
cd strategy/research
python3 data.py --fetch --symbol BTCUSDT --interval 1h --market futures \
  --start 2023-11-01 --end 2026-11-01 --out /tmp/btc_1h.csv --funding-out /tmp/btc_funding.csv
python3 walk_forward.py --csv /tmp/btc_1h.csv --funding-csv /tmp/btc_funding.csv --mode select \
  --out report_select.md --json report_select.json
python3 walk_forward.py --csv /tmp/btc_1h.csv --funding-csv /tmp/btc_funding.csv --mode fixed \
  --out report_fixed.md --json report_fixed.json
```

Check the SHA-256 of the fetched CSVs first: a different download gives different numbers.
