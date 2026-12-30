# Grid bot backtest, 2023-11-01 to 2026-11-30 (1h bars)

Research only, not investment advice. Read-only: public Binance spot bars, no credentials, no orders.
Settings: SYMBOL_DEFAULTS of real_grid_bot.py, prices x 33.0 THB/USDT, fee 0.1% per side, capital base 3,000 THB per symbol.

| Symbol | Mode | Total THB | Realized | Open lots | Fees | Round trips | Win rate | Stops | Max DD THB | Peak inventory THB | Halted | Bear-paused | B&H same capital | p (30d) | Gate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| BTC | as_live | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 100% | 0% | 1 | 1.00 | FAIL |
| BTC | resume | -2,209 | 0 | -2,209 | 0 | 0 | n/a | 0 | 9,909 | 12,734 | 13% | 19% | 8,827 | 0.83 | FAIL |
| ETH | as_live | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 100% | 0% | -0 | 1.00 | FAIL |
| ETH | resume | -928 | -930 | 2 | 592 | 1628 | 64% | 404 | 1,419 | 2,292 | 14% | 24% | -268 | 0.19 | FAIL |
| BNB | as_live | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 100% | 0% | 1 | 1.00 | FAIL |
| BNB | resume | -528 | -529 | 1 | 191 | 457 | 61% | 144 | 804 | 2,312 | 14% | 20% | 2,983 | 0.22 | FAIL |
| SOL | as_live | 10 | 10 | 0 | 1 | 5 | 80% | 0 | 6 | 202 | 100% | 0% | 146 | 0.32 | FAIL |
| SOL | resume | -1,602 | -1,605 | 3 | 623 | 1376 | 59% | 404 | 1,872 | 4,117 | 17% | 29% | 2,973 | 0.04 | FAIL |
| XRP | as_live | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 100% | 0% | 1 | 1.00 | FAIL |
| XRP | resume | -173 | -175 | 2 | 295 | 893 | 60% | 254 | 539 | 2,145 | 15% | 27% | 1,094 | 0.65 | FAIL |

## First halt per symbol (as_live)

- BTC: extreme at bar time 1699387200000
- ETH: extreme at bar time 1699196400000
- BNB: extreme at bar time 1699189200000
- SOL: extreme at bar time 1699380000000
- XRP: extreme at bar time 1699200000000

## Gate failures

- BTC (as_live): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); halted more than half the time
- BTC (resume): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); drawdown above 25% of the 3,000 THB capital base
- ETH (as_live): loses money over the period; 30-day results are not significantly above zero (p >= 0.05); halted more than half the time
- ETH (resume): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); drawdown above 25% of the 3,000 THB capital base
- BNB (as_live): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); halted more than half the time
- BNB (resume): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); drawdown above 25% of the 3,000 THB capital base
- SOL (as_live): does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); halted more than half the time
- SOL (resume): loses money over the period; does not beat buy-and-hold of the same capital; drawdown above 25% of the 3,000 THB capital base
- XRP (as_live): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05); halted more than half the time
- XRP (resume): loses money over the period; does not beat buy-and-hold of the same capital; 30-day results are not significantly above zero (p >= 0.05)

Columns: Total = realized + open lots marked at the last close. B&H same capital = buying, at the first tick, the peak inventory cost the grid reached and holding to the end. p = one-sample t-test of 30-day P&L / capital base. See the module docstring for what the replay simplifies.
