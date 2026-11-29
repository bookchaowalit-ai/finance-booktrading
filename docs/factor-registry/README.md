# Crypto Factor Registry

`crypto-factor-registry.yaml` holds every factor the trading system should be checked against,
for the markets this repository trades today: crypto spot (Binance TH, Binance Global, Bitkub),
Binance USDⓈ-M perpetuals (paper and testnet only) and Polymarket (paper only).
Each factor is mapped to the code, tests and docs that cover it.

The universal framework has 25 audit domains with 10 factors each. The framework listed only 9 for
Money Management, so one was added (`CR-13-10`), and the kill switch is split into halt (`CR-25-06`)
and reset (`CR-25-11`). Equity fundamentals do not apply to tokens, so domain 03 holds token
fundamentals instead. `CX` adds 6 crypto-specific factors. The total is 257, of which 2 are `n/a`.

## Fields

| Field | Meaning |
|---|---|
| `id` | `CR-<domain>-<nn>`; stable, never reused |
| `definition` | what is measured, or the formula |
| `data_source`, `markets` | where the data comes from; which markets the factor applies to |
| `threshold` | the limit enforced today; a `target:` prefix means a goal that is not enforced (`-` = none set) |
| `validation` | how the factor is meant to be proved |
| `evidence` | repository paths that implement or test it |
| `status` | 0 none · 1 designed/documented · 2 implemented · 3 tested · 4 validated with recorded evidence · 5 live and monitored |
| `gap` | what is missing |

## Snapshot 2026-11-29 (origin/main `db17545`)

The mapping came from reading the code, tests and docs. No tests or backtests were run for it, so a
`3` means a test exists, not that it passed today.

**Score 346 / 1275 (27%)** over 255 scored factors (2 more are marked `n/a` and not scored).
51 factors are tested or better and 85 have nothing. No factor is at 5: nothing here is evidenced as
monitored on a live run. The latest recorded Polymarket paper-bot state is halted by its kill switch (`docs/EVIDENCE_LOG.md`, 2026-08-11, a local Redis reconstruction, not a check of a deployment); the current live state
of the Binance TH grid is not recorded with a date, so it is not assumed either way.

`status` is the lowest status across the factor's `markets`; `n/a` factors are left out of the score. Where markets differ, `status_by_market`
gives each one; for example the kill switch is validated (4) on the Polymarket paper bot only.

| Domain | Factors | Avg status (0–5) | Tested+ | None |
|---|---|---|---|---|
| 01 Market Structure | 10 | 2.0 | 4 | 2 |
| 02 Macroeconomics | 10 | 0.0 | 0 | 10 |
| 03 Token Fundamentals | 10 | 1.5 | 3 | 1 |
| 04 Technical Analysis | 10 | 1.3 | 2 | 4 |
| 05 Quantitative Factors | 10 | 0.6 | 0 | 6 |
| 06 Market Microstructure | 10 | 1.0 | 1 | 5 |
| 07 Sentiment Analysis | 9 | 1.3 | 1 | 3 |
| 08 Intermarket Analysis | 10 | 1.0 | 0 | 4 |
| 09 Strategy Design | 10 | 2.3 | 5 | 0 |
| 10 Statistical Validation | 10 | 0.7 | 1 | 7 |
| 11 Backtesting | 10 | 2.1 | 5 | 2 |
| 12 Risk Management | 10 | 1.1 | 2 | 4 |
| 13 Money Management | 10 | 1.9 | 2 | 0 |
| 14 Portfolio Management | 10 | 0.6 | 0 | 6 |
| 15 Performance Analytics | 10 | 1.5 | 2 | 3 |
| 16 Execution Management | 10 | 1.8 | 4 | 2 |
| 17 Transaction Economics | 9 | 1.2 | 3 | 4 |
| 18 Data Engineering | 10 | 2.3 | 4 | 0 |
| 19 AI & Machine Learning | 10 | 0.7 | 0 | 6 |
| 20 Trading Engineering | 10 | 2.5 | 5 | 0 |
| 21 Infrastructure | 10 | 1.0 | 0 | 3 |
| 22 Security | 10 | 1.6 | 2 | 2 |
| 23 Regulation & Compliance | 10 | 0.7 | 1 | 5 |
| 24 Trading Psychology | 10 | 1.0 | 1 | 5 |
| 25 Governance & Operations | 11 | 1.7 | 2 | 1 |
| CX Crypto-specific | 6 | 2.0 | 1 | 0 |

Strongest: trading engineering, data engineering, execution and backtesting. The kill-switch
halt (`CR-25-06`) and drawdown limit (`CR-12-03`) reach 4 only on the Polymarket paper bot, where the
kill switch fired at a 15.84% drawdown; on grid and futures they are at most tested.
Weakest: statistical validation, portfolio, macro, quant factors and ML.

## Research gaps, in order

These gaps come from the framework's research gate (F-G3, out-of-sample and robustness validation).
They are not the project's own gates: money moves only by the evidence in
[`docs/READINESS_CHECKLIST.md`](../READINESS_CHECKLIST.md) (Gate 3 = micro-live with dry-run,
drawdown, kill-switch and per-order approval evidence). Closing a research gap never replaces that evidence.

1. `CR-10-03` / `CR-10-04` / `CR-10-09`: test whether returns are significant, put confidence
   intervals on Sharpe and correct for the parameter sweep (deflated Sharpe).
2. `CR-11-07`: Monte Carlo trade-order bootstrap, to get a drawdown distribution.
3. `CR-12-01..04` / `CR-12-09`: historical VaR and CVaR, crash and regime stress scenarios, risk of ruin.
4. `CR-01-10`: extend RealGrid's ATR volatility regime to trend/crash labels, test it, and report metrics per regime.
5. `CR-15-06` / `CR-15-10`: expectancy in R and P&L attribution by strategy, signal and cost.
6. `CR-11-05`: commit a walk-forward report with the gate verdict (none is in the repository).
7. `CR-25-10`: post-mortem of the 15.84% paper drawdown.
8. `CR-21-08`: the README claims daily backups, but no backup job is in the repository (backups are a project Gate 4 item).
9. `CR-20-03`: the Go `TradeHandler.PlaceOrder` path does not pass the Python pre-trade risk check.
10. `CR-12-07`: the 10% per-asset cap is declared but not enforced.

## Known gaps in this registry

Three rounds of independent review tightened the evidence. Remaining precision issues are tracked here
instead of in further rewrite rounds:

- Many factors share the default `markets: [crypto_spot, crypto_perp]`; where only one bot implements a
  factor, the other market's status may be overstated. Per-market review is done for risk, money, kill
  switch, execution and cost factors only.
- Statuses come from reading code and tests at one commit; no test or backtest was run for this mapping.
- Open review items (round 4, 2026-11-29), not yet reflected in the rows:
  - `CR-25-11`: the reset token rules for spot grid and Polymarket differ; the row treats them as one.
  - The research-gaps note mentions project Gate 3, which covers the Polymarket bot, not every market.
  - `CR-12-06`: the spot cap credit applies to the Python RealGrid only, not the Go live grid.
  - `CR-16-04`: paper-gateway slippage simulation is not the bots' order path.
  - `CR-16-05`: partial-fill evidence is spot grid only; perp is unproven.
  - `CR-13-07`: the liquidation buffer is computed from testnet position data.
  - `CR-CX-02`: writing EVM events to the lake is not covered by the cited test.
  - `CR-12-04` and nearby rows: some `threshold` values mix backtest assumptions or targets with enforced limits.

## Keeping it current

Edit the YAML by hand and keep the ids stable. When a factor changes, update its `status`, `evidence`
and `gap`, then refresh the table above. A factor moves to 4 only with a committed report or an
`docs/EVIDENCE_LOG.md` entry, and to 5 only when it is monitored on a live (micro-live or production) run.
