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

## Snapshot 2026-11-29 (origin/main `db17545`, review rounds 4–6 applied)

The mapping came from reading the code, tests and docs. No tests or backtests were run for it, so a
`3` means a test exists, not that it passed today.

**Score 384 / 1275 (30%)** over 255 scored factors (2 more are marked `n/a` and not scored).
60 factors are tested or better and 74 have nothing. No factor is at 5: nothing here is evidenced as
monitored on a live run. The latest recorded Polymarket paper-bot state is halted by its kill switch (`docs/EVIDENCE_LOG.md`, 2026-08-11, a local Redis reconstruction, not a check of a deployment); the current live state
of the Binance TH grid is not recorded with a date, so it is not assumed either way.

`status` is the lowest status across the factor's `markets`; `n/a` factors are left out of the score. Where markets differ, `status_by_market`
gives each one; for example the kill switch is tested (3) on the Polymarket paper bot but only implemented (2) on grid and futures.

| Domain | Factors | Avg status (0–5) | Tested+ | None |
|---|---|---|---|---|
| 01 Market Structure | 10 | 2.3 | 5 | 1 |
| 02 Macroeconomics | 10 | 0.0 | 0 | 10 |
| 03 Token Fundamentals | 10 | 1.5 | 3 | 1 |
| 04 Technical Analysis | 10 | 1.3 | 2 | 4 |
| 05 Quantitative Factors | 10 | 0.6 | 0 | 6 |
| 06 Market Microstructure | 10 | 1.0 | 1 | 5 |
| 07 Sentiment Analysis | 9 | 1.3 | 1 | 3 |
| 08 Intermarket Analysis | 10 | 1.0 | 0 | 4 |
| 09 Strategy Design | 10 | 2.3 | 5 | 0 |
| 10 Statistical Validation | 10 | 1.6 | 4 | 4 |
| 11 Backtesting | 10 | 2.6 | 6 | 1 |
| 12 Risk Management | 10 | 2.7 | 6 | 0 |
| 13 Money Management | 10 | 1.9 | 2 | 0 |
| 14 Portfolio Management | 10 | 0.6 | 0 | 6 |
| 15 Performance Analytics | 10 | 2.3 | 4 | 1 |
| 16 Execution Management | 10 | 1.4 | 2 | 3 |
| 17 Transaction Economics | 9 | 1.2 | 3 | 4 |
| 18 Data Engineering | 10 | 2.3 | 4 | 0 |
| 19 AI & Machine Learning | 10 | 0.7 | 0 | 6 |
| 20 Trading Engineering | 10 | 2.5 | 5 | 0 |
| 21 Infrastructure | 10 | 1.0 | 0 | 3 |
| 22 Security | 10 | 1.6 | 2 | 2 |
| 23 Regulation & Compliance | 10 | 0.7 | 1 | 5 |
| 24 Trading Psychology | 10 | 1.0 | 1 | 5 |
| 25 Governance & Operations | 11 | 1.9 | 3 | 0 |
| CX Crypto-specific | 6 | 1.8 | 0 | 0 |

Strongest: trading engineering, data engineering, execution and backtesting. The kill-switch
halt (`CR-25-06`) and drawdown limit (`CR-12-03`) are tested on the Polymarket paper bot only. The
15.84% halted state in `docs/EVIDENCE_LOG.md` is a reconstruction, not a logged trigger, so neither
factor is validated (4) yet.
Weakest: statistical validation, portfolio, macro, quant factors and ML.

## Research gaps, in order

These gaps come from the framework's research gate (F-G3, out-of-sample and robustness validation).
They are not the project's own gates: money moves only by the evidence in
[`docs/READINESS_CHECKLIST.md`](../READINESS_CHECKLIST.md) (its Gate 3 micro-live evidence is written for the
Polymarket bot; `docs/BTCTHB_GRID_RESEARCH.md` makes the spot grid wait for 7+ days of paper, a dry run and
Gate 3 approval, but there is no spot-specific micro-live checklist; perpetuals have none). Closing a research gap never replaces that evidence.

1. ~~`CR-10-03` / `CR-10-04` / `CR-10-09`~~ done 2026-11-29: `strategy/research/significance.py` adds a
   t-test and bootstrap p-value, Sharpe and win-rate CIs, and the deflated Sharpe to every walk-forward
   report (gate options `--gate-max-p-value`, `--gate-min-dsr`, off by default). Its tests were run for this
   update. Still open: run it on real data and commit the report (item 6); grid bots are not covered.
2. ~~`CR-11-07`~~ done 2026-11-29: `strategy/research/monte_carlo.py` bootstraps closed-trade returns
   in every walk-forward row. On real BTCUSDT data the best fixed variant breaches the 25% drawdown limit in
   55% of paths (p95 43.7%); the train-selected rule in 100%. Still open: block bootstrap for clustered
   trades, and the grid bots.
3. ~~`CR-12-01` / `CR-12-02` / `CR-12-04` / `CR-12-09`~~ done 2026-11-29 for the research strategy:
   `strategy/research/risk_metrics.py` (daily VaR/CVaR, crash/flash/pump shocks while in a position) and
   risk of ruin in `monte_carlo.py`. Real data: every 5x variant is liquidated in all crash scenarios; the
   train-selected rule has an 86% risk of ruin. Still open: historical regime stress (replaying 2020/2022
   crashes), VaR on live or paper positions, and the grid bots.
4. ~~`CR-01-10`~~ done 2026-11-29: `strategy/research/regimes.py` labels bars bull / bear / range / crash
   (causal, 30-day lookback) and every walk-forward report breaks returns down by regime; RealGrid's ATR
   regime now has tests (`strategy/tests/test_real_grid_regime.py`). Found and fixed with owner approval
   (2026-11-29): RealGrid's `high_vol` branch was dead (`REGIME_THRESHOLDS["high_vol"]` = 90 = `extreme`), so
   the 75-90th percentile was treated as normal; it is now 75, and the high_vol spacing (1.5x the symbol
   default) no longer compounds every tick. Not deployed yet. Still open: the grid bot does not use the
   trend/crash labels; 2 bear and 1 crash window are too few to judge those regimes.
5. ~~`CR-15-06` / `CR-15-10`~~ done 2026-11-29: `strategy/research/attribution.py` adds net expectancy per
   trade (currency and R, 1R = average net loss because the strategy has no stop-loss) and splits P&L into
   gross, slippage, fees and funding, by side, exit reason and chosen variant. Real data: costs take 98% of
   the train-selected rule's gross profit (expectancy about 0R); the best fixed variant earns +0.20R. Still
   open: the grid bots' own fills, and attribution by entry indicator.
6. ~~`CR-11-05`~~ done 2026-11-29: [`docs/research/walk-forward-2026-11-29/`](../research/walk-forward-2026-11-29/README.md)
   on 3 years of real BTCUSDT data. Verdict **FAIL**: no variant is significant (select p 0.98; best fixed
   variant p 0.15, deflated Sharpe P 0.26 over 90 trials) and none passes the gate. The EMA/ADX research
   strategy is not cleared; the grid bots are not covered.
7. ~~`CR-25-10`~~ done 2026-11-29 for Polymarket: [`docs/postmortems/2026-11-29-polymarket-paper-drawdown.md`](../postmortems/2026-11-29-polymarket-paper-drawdown.md).
   The 15.84% is cash drawdown that counts open stakes as loss, and the kill trigger was never recorded.
   Drawdown is now on mark-to-market equity (2026-11-29). Open: recording the kill reason, a trade-level journal.
8. `CR-21-08`: the README claims daily backups, but no backup job is in the repository (backups are a project Gate 4 item).
9. `CR-20-03`: the Go `TradeHandler.PlaceOrder` path does not pass the Python pre-trade risk check.
10. `CR-12-07`: the 10% per-asset cap is declared but not enforced.
11. `CR-25-11`: outside `ENVIRONMENT=production`, the spot `POST /api/risk/reset` allows anonymous
    calls when `AUTH_TOKEN` is unset (the Polymarket reset always fails closed); make it fail closed
    and test that case.

## Known gaps in this registry

Four rounds of independent review tightened the evidence. Remaining precision issues are tracked here
instead of in further rewrite rounds:

- Many factors share the default `markets: [crypto_spot, crypto_perp]`; where only one bot implements a
  factor, the other market's status may be overstated. Per-market review is done for risk, money, kill
  switch, execution and cost factors only.
- Statuses come from reading code and tests at one commit; no test or backtest was run for this mapping.
- Review round 4 (2026-11-29) is applied in the rows: `CR-12-04`, `CR-12-06`, `CR-13-07`, `CR-16-04`,
  `CR-16-05`, `CR-25-11` and `CR-CX-02` were narrowed or lowered, and the Gate 3 note above is scoped.
  `CR-12-04` thresholds now say `target:` where nothing enforces them; other rows may still mix the two.
- Review round 5 (2026-11-29): `CR-25-11`, `CR-13-07`, `CR-CX-06` and `CR-CX-02` are fixed in the rows.
  Still open, not yet reflected in the rows:
  - The score credits some markets without evidence for them: for example `CR-20-07` gives spot and perp 3
    from a Polymarket-only test, and `CR-13-09` cites a Polymarket test without listing Polymarket.
  - `CR-13-01`: the 1% limit is order notional on the spot grid but loss-at-stop budget on futures.
  - `CR-01-05`: the 5,000 USD liquidity veto runs in the on-chain scanner, not as a CEX order gate.
  - `CR-01-08` / `CR-06-03`: the cited cross-exchange arb code measures inter-venue price gaps, not quoted
    bid–ask spread.
  - P3: `CR-CX-04` funding signal feeds the spot paper grid, not the perp bot; `CR-13-06` misses the
    30 THB reserve that RealGrid already enforces.

- Review round 6 (2026-11-29): `CR-25-06`, `CR-12-03` (Polymarket 4 → 3), `CR-12-06` (Go cap added) and
  the Gate 3 note are fixed. Still open, not yet reflected in the rows:
  - `CR-13-01`, `CR-20-03`: futures sizing and order checks use `FuturesBot._calculate_quantity`, not the
    grid's `check_order_allowed`; the rows treat them as one rule.
  - `CR-10-03`, `CR-11-07`, `CR-11-09`, `CR-15-06`: research criteria are written without the `target:` prefix.
  - `CR-16-04`, `CR-16-06`, `CR-20-08`: execution credit comes from the on-chain paper gateway, not CEX bot tests.
  - `CR-09-04`, `CR-09-05`: futures stop-loss / take-profit are credited from spot or backtest code.
  - `CR-18-01`, `CR-18-05`, `CR-18-09`: kline evidence points at on-chain (Solana) tests.
  - `CR-20-07`: Redis state recovery is tested for Polymarket only; RealGrid save/load has its own test.

## Keeping it current

Edit the YAML by hand and keep the ids stable. When a factor changes, update its `status`, `evidence`
and `gap`, then refresh the table above. A factor moves to 4 only with a committed report or an
`docs/EVIDENCE_LOG.md` entry, and to 5 only when it is monitored on a live (micro-live or production) run.
