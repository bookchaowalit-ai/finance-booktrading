# Trend-following backtest, 2018-07 to 2026-11

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.
Tool: `strategy/research/momentum_backtest.py` (design and gate in its docstring). Full tables:
[report.md](report.md), [report.json](report.json).

## Verdict

**One weak candidate for paper trading: `sma50`.** Hold each of BTC, ETH, BNB, XRP and SOL (1/N of the
book) while its daily close is above its 50-day average, cash otherwise; trade at the next day's close. It
is the first rule in this repo to pass a pre-set gate, but its lead in recent years is thin. It is not
cleared for real money.

| | CAGR | Sharpe | Max drawdown | Sharpe 2018-22 / 2022-26 |
|---|---:|---:|---:|---|
| Basket held (benchmark) | 40.3 % | 0.84 | 79.5 % | 0.96 / 0.70 |
| `sma50` | 62.3 % | 1.32 | 52.2 % | 1.66 / 0.86 |

- The gain is lower risk, not a higher daily return: the mean daily excess over the held basket is about
  zero (p 0.92). Being out of the market about half the time cut the drawdown from 80 % to 52 % and the
  2022 loss from -71 % to -39 %. Less volatility drag is what lifts the compound return.
- Most of the lead comes from 2018-2022. Since 2022-09 the Sharpe is 0.86 against 0.70.
- The other four variants (`sma100`, `sma200`, `tsmom90`, `tsmom180`) fail: their Sharpe is below the
  held basket's in the second half.

## Robustness (`sma50` unless stated)

| Check | CAGR | Sharpe | Max DD | Sharpe halves | Basket held: Sharpe / DD (halves) |
|---|---:|---:|---:|---|---|
| Costs 30 bps | 56.4 % | 1.23 | 54.0 % | 1.59 / 0.75 | 0.83 / 79.7 % (0.95 / 0.69) |
| Costs 50 bps | 48.9 % | 1.12 | 56.3 % | 1.50 / **0.61** | 0.81 / 79.9 % (0.93 / 0.67) |
| Trade two days late | 57.6 % | 1.22 | 55.1 % | 1.61 / 0.71 | 0.84 / 79.5 % (0.96 / 0.70) |
| 30-day average | 60.0 % | 1.28 | 57.4 % | 1.60 / 0.88 | 0.84 / 79.5 % (0.96 / 0.70) |
| 40-day average | 68.4 % | 1.39 | 55.4 % | 1.64 / 1.08 | 0.84 / 79.5 % (0.96 / 0.70) |
| 60-day average | 61.2 % | 1.28 | 51.4 % | 1.64 / 0.82 | 0.84 / 79.5 % (0.96 / 0.70) |
| 75-day average | 50.6 % | 1.12 | 57.5 % | 1.47 / **0.65** | 0.84 / 79.5 % (0.96 / 0.70) |
| BTC + ETH only | 50.9 % | 1.14 | 58.0 % | 1.40 / 0.81 | 0.68 / 76.4 % (0.75 / 0.60) |
| BTC only | 42.2 % | 1.04 | 60.2 % | 1.11 / 0.98 | 0.72 / 76.6 % (0.68 / 0.82) |
| ETH only | 53.1 % | 1.03 | 57.6 % | 1.37 / 0.57 | 0.60 / 82.5 % (0.75 / 0.41) |

The rule always cuts the drawdown by about a third and keeps a higher Sharpe over the whole period. In the
second half its lead is small and turns negative (bold) with 50 bps costs or a 75-day average.

## Limits

- **Survivorship:** the five coins are today's large caps, picked with hindsight. Coins that fell out of
  the top in 2018-2026 are not in the test. BTC alone (no selection) still beats holding it.
- **Drawdown is still above 50 %.** A real-money version needs position sizing and a hard loss limit.
- The second half is much weaker than the first; only one major bear market (2022) is in the sample.
- Prices are Binance global USDT spot, not Binance TH THB pairs; daily closes.

## Review

An independent Codex review of the first version found that trades happened at the signal's own close,
rebalancing drift was not charged, gaps were skipped, calendar days without bars were dropped and the BTC
benchmark was not aligned by date; a second review added no trades on a day without a bar and the fee on the
  value at the close. All are fixed in this version (default one-day lag, drift-based
turnover, carried-forward closes, a full calendar, date alignment); the numbers above are after the fixes.

## Next step

Paper-trade `sma50` on the THB pairs for at least 8 weeks and compare with this backtest before any real
money (the RUNBOOK micro-live prerequisites still apply). Keep looking for a stronger rule meanwhile.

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
