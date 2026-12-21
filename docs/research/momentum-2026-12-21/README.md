# Trend-following backtest, 2018-07 to 2026-11

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.
Tool: `strategy/research/momentum_backtest.py` (design and gate in its docstring). Full tables:
[report.md](report.md), [report.json](report.json).

## Verdict

**One candidate for paper trading: `sma50`.** Hold each of BTC, ETH, BNB, XRP and SOL (1/N of the book)
while its daily close is above its 50-day average, cash otherwise. It is the first rule in this repo to pass
a pre-set gate. It is not cleared for real money.

| | CAGR | Sharpe | Max drawdown | Sharpe 2018-22 / 2022-26 |
|---|---:|---:|---:|---|
| Basket held (benchmark) | 41.8 % | 0.85 | 79.3 % | 0.98 / 0.71 |
| `sma50` | 68.0 % | 1.41 | 48.1 % | 1.67 / 1.09 |

- The gain is lower risk, not a higher daily return: the mean daily excess over the held basket is about
  zero (p 0.99). Being out of the market about half the time cut the drawdown from 79 % to 48 % and the
  2022 loss from -71 % to -34 %. Less volatility drag is what lifts the compound return.
- The other four variants (`sma100`, `sma200`, `tsmom90`, `tsmom180`) fail: their Sharpe is below the
  held basket's in the second half.

## Robustness (`sma50` unless stated)

| Check | CAGR | Sharpe | Max DD | Sharpe halves | Basket held: Sharpe / DD |
|---|---:|---:|---:|---|---|
| Costs 30 bps | 62.6 % | 1.33 | 50.0 % | 1.61 / 0.99 | 0.85 / 79.3 % |
| Costs 50 bps | 55.7 % | 1.23 | 52.5 % | 1.52 / 0.86 | 0.85 / 79.3 % |
| Trade one day late | 63.3 % | 1.33 | 52.1 % | 1.68 / 0.87 | 0.85 / 79.3 % |
| 40-day average | 60.4 % | 1.31 | 55.9 % | 1.56 / 1.00 | 0.85 / 79.3 % |
| 60-day average | 58.6 % | 1.26 | 50.8 % | 1.50 / 0.96 | 0.85 / 79.3 % |
| 30-day average | 51.5 % | 1.17 | 59.2 % | 1.51 / 0.72 | 0.85 / 79.3 % |
| BTC + ETH only | 53.9 % | 1.19 | 56.2 % | 1.23 / 1.20 | 0.69 / 76.3 % |
| BTC only | 49.8 % | 1.17 | 58.5 % | 1.15 / 1.24 | 0.72 / 76.6 % |
| ETH only | 50.8 % | 1.02 | 55.2 % | 1.08 / 0.98 | 0.61 / 82.5 % |

The rule keeps its lead over holding across costs, a day of delay, nearby averages and single coins.

## Limits

- **Survivorship:** the five coins are today's large caps, picked with hindsight. Coins that fell out of
  the top in 2018-2026 are not in the test. BTC alone (no selection) still passes the comparison.
- **Drawdown is still about 50 %.** A real-money version needs position sizing and a hard loss limit.
- The second half is weaker than the first (Sharpe 1.09 vs 1.67). Only one major bear market (2022) is out
  of sample for the second half.
- Prices are Binance global USDT spot, not Binance TH THB pairs; daily closes, trading at the close.

## Next step

Paper-trade `sma50` on the THB pairs for at least 8 weeks, comparing paper results with this backtest
before any real money (the RUNBOOK micro-live prerequisites still apply).

## Data

Binance spot public klines, 1d, 2018-01-01 to 2026-11-30 UTC (SOL from 2020-08, XRP from 2018-05).
SHA-256 (CSV not committed): BTCUSDT `4f5abdd4aae8e9aa988823de6fa2a62489c2e40277e6a19288ab622105390399`,
ETHUSDT `2d2f7dbb43433a10413d7cc068f1a45e02f286a9820df24367fd8370675529c6`,
BNBUSDT `561a35932eda57d79132a4768b49af5c7536983132f8d09f789bf58e672d8884`,
XRPUSDT `d068dc5c1728cd44e6098aae6d6f91975f3842d0c108fc8357c1224f652fe1fe`,
SOLUSDT `b9fb2c5a071fa91e8339290a73fea0574ddb5828a81f8d554539b3014ae3f3f2`.

## Reproduce

```bash
cd strategy/research
for s in BTC ETH BNB XRP SOL; do
  python3 data.py --fetch --symbol ${s}USDT --interval 1d --market spot \
    --start 2018-01-01 --end 2026-12-01 --out /tmp/${s}USDT_1d.csv
done
python3 momentum_backtest.py $(for s in BTC ETH BNB XRP SOL; do echo --csv $s=/tmp/${s}USDT_1d.csv; done) \
  --out /tmp/report.md --json /tmp/report.json
```
