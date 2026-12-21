# Grid bot backtest, 2023-11-01 to 2026-11-30

Research only, not investment advice. Read-only tooling: public market data, no credentials, no orders.
Tool: `strategy/research/grid_backtest.py` (replays `RealGridBot._tick` on hourly bars; its docstring lists
what it mirrors and what it simplifies). Full tables: [report.md](report.md), [report.json](report.json).

## Verdict

**FAIL: the grid bot as configured loses money on all five pairs and does not beat holding the coin.**

- As the live code runs (`as_live`), every symbol halts for good within the first week (2023-11-05 to
  2023-11-07): the ATR regime reaches `extreme` (ATR at or above the 90th percentile of the last 100 hours),
  which sets `state.halted`, and only a manual enable clears it. ATR is in its top decile about one hour in
  ten, so the live grid cannot run unattended for long.
- With halts lifted when their cause clears (`resume`), the `SYMBOL_DEFAULTS` lose on every pair over three
  years: ETH -928 THB, BNB -528, SOL -1,602, XRP -173, BTC (buy-only) -2,209 on open lots. Drawdowns reach
  539 to 9,909 THB against the 3,000 THB capital base. None of the 30-day results is significantly above zero.
- Win rates of 59 to 64 % hide the losses: 144 to 404 stop-loss exits per pair, and sells that close lots
  bought above the sell price.

## Sensitivity (resume mode, total THB over three years)

| Pair | Defaults | No stop-loss | Stop-loss 8 % | Fixed 4 %, no stop | No compounding, no stop |
|---|---:|---:|---:|---:|---:|
| ETH | -928 | -1,161 | -1,319 | -445 | -1,161 |
| BNB | -528 | -430 | -391 | +216 | -430 |
| SOL | -1,602 | -1,820 | -1,644 | +213 | -1,738 |
| XRP | -173 | -5 | +87 | +141 | +170 |

The best variant (fixed 4 % spacing, no stop-loss) makes about +140 to +220 THB in three years on BNB, SOL
and XRP, on 1,300 to 4,200 THB of inventory. That is not significant, and it is below buying and holding the
same capital on BNB and SOL. No variant tested is worth real money.

## Code findings in `real_grid_bot.py` (fixed 2026-12-21, see docs/EVIDENCE_LOG.md)

1. **Extreme regime is a permanent halt.** `_apply_regime_adjustment` sets `state.halted = True` for
   `extreme`; nothing clears it except `enable()`. A pause that lifts when the regime leaves `extreme` was
   probably intended.
2. **The bear filter skips the stop-loss.** `_tick` returns after `_handle_bear_market` before
   `_check_stop_loss`, so lots are never stopped out while SMA10 < SMA30, exactly when prices fall.
3. **`max_position` is never enforced.** It is set per symbol but no code reads it; held inventory grows with
   every BUY fill (only open orders count toward the portfolio notional cap).
4. **Grid sells can close lots at a loss.** A SELL takes the highest lot below its price, then the oldest
   lots; when no lot is below it, it sells the oldest lot even if that lot cost more.

## Data

- Binance spot public klines, 1h, 2023-11-01 00:00 to 2026-11-30 23:00 UTC, 27,024 bars per pair, times a
  constant 33 THB/USDT (the grid works in percent; the rate changes trade size in THB, not the shape).
- SHA-256 (CSV not committed): BTCUSDT `1015c0fdf38fa6bcb887806b26b0999050d9fc937ca8e1f0f5713df439b62efa`,
  ETHUSDT `427dbdad709e6af58b5b86c34528bcd94fd8363e3752f69473fb8cb6aaeff488`,
  BNBUSDT `26d9c2580c8ca4f7455bddf1abc7abe65ae3d4d72da35fc2213babdab7ca3187`,
  SOLUSDT `5e32199c567f121fdcd97d02f5de740912423ef7d95752f7e113ccb3869e59e7`,
  XRPUSDT `453d942d434f2897b804fb71af078c1eeb7876679583cf4bb55773fa6ca09c54`.
- The THB pairs on Binance TH and the micro-cap pairs (ASTER, ATH, PLUME, VELO, ZENT) are not tested.

## Reproduce

```bash
cd strategy/research
for s in BTC ETH BNB SOL XRP; do
  python3 data.py --fetch --symbol ${s}USDT --interval 1h --market spot \
    --start 2023-11-01 --end 2026-12-01 --out /tmp/${s}USDT_1h.csv
done
python3 grid_backtest.py $(for s in BTC ETH BNB SOL XRP; do echo --csv $s=/tmp/${s}USDT_1h.csv; done) \
  --out /tmp/report.md --json /tmp/report.json
```
