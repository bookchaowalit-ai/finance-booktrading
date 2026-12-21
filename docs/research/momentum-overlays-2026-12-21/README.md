# Trend-following overlays: ensemble and volatility sizing, 2018-07 to 2026-11

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.
Follows [momentum-2026-12-21](../momentum-2026-12-21/README.md); same data, engine, costs (15 bps), one-day
lag and gate. Full tables: [report.md](report.md), [report.json](report.json).

## Question

`sma50` passed with a thin lead since 2022 and a drawdown above 50 %. Do two standard additions make it
stronger? Both were fixed before their results were seen, and all nine rules count as trials in the
deflated Sharpe.

- `ens`: hold the share of the 20 / 50 / 100 / 200-day averages the close is above (less reliance on 50).
- `_vt`: scale each coin's slot down to 50 % annual volatility (30-day realized), never above the slot.
- `hold_vt`: the held basket with only that scaling (does sizing alone help?).

## Verdict

**No stronger rule. Volatility sizing is a risk dial on `sma50`, worth keeping for any real-money version.**

| | CAGR | Sharpe | Max DD | Sharpe halves | Gate |
|---|---:|---:|---:|---|---|
| Basket held | 40.3 % | 0.84 | 79.5 % | 0.96 / 0.70 | |
| `sma50` | 62.3 % | 1.32 | 52.2 % | 1.66 / 0.86 | PASS |
| `ens` | 55.4 % | 1.24 | 51.2 % | 1.59 / 0.79 | PASS |
| `sma50_vt` | 39.1 % | 1.27 | 42.7 % | 1.63 / 0.88 | PASS |
| `ens_vt` | 36.2 % | 1.25 | 40.1 % | 1.63 / 0.83 | PASS |
| `hold_vt` | 29.0 % | 0.78 | 63.8 % | 0.82 / 0.73 | FAIL |

- No overlay raises the Sharpe above `sma50`'s. Sizing trades return for drawdown: about 1.3 Sharpe at every
  target, with a 37 % / 43 % / 47 % drawdown at a 40 % / 50 % / 60 % volatility target.
- Sizing alone does not help (`hold_vt` fails): the trend filter is what earns the improvement.
- `ens` is less robust than `sma50`: its second-half lead turns into a loss with two days of delay or on ETH
  alone, where `sma50` holds.

## Robustness (second-half Sharpe vs the held basket's)

| Check | `sma50` | `ens` | `sma50_vt` | `ens_vt` |
|---|---|---|---|---|
| Costs 50 bps | 0.61 vs 0.67 loses | 0.52 vs 0.67 loses | 0.59 vs 0.67 loses | 0.54 vs 0.67 loses |
| Two days late | 0.71 vs 0.70 | 0.63 vs 0.70 loses | 0.73 vs 0.70 | 0.67 vs 0.70 loses |
| BTC only | 0.98 vs 0.82 | 0.89 vs 0.82 | 0.98 vs 0.82 | 0.91 vs 0.82 |
| ETH only | 0.57 vs 0.41 | 0.41 vs 0.41 loses | 0.57 vs 0.41 | 0.46 vs 0.41 |

## What changes

- The paper job (`sma_paper.py`) keeps trading `sma50` on paper and now also reports `sma50_vt` beside it,
  so the 2027-02-14 review can pick the sizing with live numbers.
- Everything else from the earlier report still applies: survivorship, a thin recent lead, no real money.
