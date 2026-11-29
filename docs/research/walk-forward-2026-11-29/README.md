# Walk-forward report, BTCUSDT perpetual 1h, 2026-11-29

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.

## Verdict

**FAIL: no variant shows a statistically significant edge, and none passes the risk gate.**

- `select` mode (pick on train, freeze, test out of sample): median window return -1.78%, Sharpe 0.02,
  t-test p 0.98, Sharpe 95% CI -1.19..1.22, probabilistic Sharpe vs 0 = 0.51. Gate FAIL.
- `fixed` mode (all 90 grid variants): 0 of 90 pass the gate. The best variant (`ema20/50-adx20`, spot)
  has p 0.15, Sharpe CI -0.12..1.90 and a deflated Sharpe probability of 0.26 after 90 trials.
- Spot buy-and-hold after costs over the same windows: median window return +1.66%, Sharpe 0.67, p 0.28.

The EMA/ADX research strategy is not cleared for leverage or real money. This says nothing about the grid
bots, which this tool does not test.

## Data and settings

- Source: Binance USDⓈ-M public klines and funding (`data.py --fetch`, no credentials).
- Range: 2023-11-01 00:00 to 2026-10-31 23:00 UTC, 26,304 hourly bars, 3,288 funding events.
- SHA-256: bars `a74dc995e8e9d716bd88722cda62d5d36e2873367673fa02f83264decfe50bda`,
  funding `59316e72a974bb201910857794588ba1bb182a43e53bfd883241fdac2db54651` (CSV not committed).
- Windows: train 2,160 / test 720 / step 720 bars (90 / 30 / 30 days), 33 non-overlapping OOS windows.
- Costs: taker 5 bps, slippage 2 bps, funding from the fetched series.
- Gate: max drawdown 25%, Sharpe >= 0, profitable windows >= 40%, must beat spot. Significance gate options
  were off; the significance columns are reported only.
- Code: `strategy/research/walk_forward.py` and `significance.py` at commit `169dc53`.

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
