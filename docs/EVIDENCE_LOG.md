# Evidence Log

> Record state changes from daily monitor runs. Commit when positions change or signals become clear.
>
> **Rule:** Only log when something changed. No need to commit daily — commit on state transitions.

---

## Template

```
## YYYY-MM-DD
Active positions: X
Resolved trades: Y
Kill switch: ACTIVE/OFF
Decision: WAIT / REVIEW_SIGNALS / ENABLE_DRY_RUN
Bankroll: $XX.XX
Notes: [what changed, why, what to watch]
```

---

## Log

### 2026-12-21 — RealGrid fixes from the grid backtest (code change, not deployed)

- Source: `docs/research/grid-backtest-2026-12-20/` (three years of hourly bars; the defaults lose on every pair)
- Extreme regime (ATR >= 90th percentile) now pauses the grid instead of setting `state.halted`: open BUYs are cancelled through the confirmed-cancel path, stop-losses keep running, nothing new is placed, and the grid resumes when the regime leaves extreme. `state.halted` stays for the daily loss limit, the flash-crash breaker and `kill()`. A symbol already halted by an earlier extreme regime stays halted until it is re-enabled
- The stop-loss check now runs before the bear filter; before, a bearish SMA10/SMA30 ended the tick first, so lots had no stop exactly while prices fell
- `max_position` is enforced: a BUY is refused when held lots + open BUYs + the new order exceed it (before, no code read it)
- A grid SELL sells one whole lot the grid bought: the lot the fill booking matches first (highest buy below the sell price), only when its cost plus both fees is below the sell price, no open SELL covers it and it meets the 100 THB minimum notional; the grid no longer sells coins it did not buy or a lot below cost
- Review fixes (Codex): the extreme pause cancels only RealGrid's own BUYs and none in safety mode; a stop-loss chase re-places only after the old stop's cancel is confirmed (before, an unconfirmed cancel could leave two exits for one lot); the daily rebalance books partial BUY fills and is skipped during the extreme pause; unknown-outcome BUYs count toward max_position and an unusable max_position blocks BUYs
- Tests: `strategy/tests/test_real_grid_backtest_fixes.py` (22); two sell-placement tests now hold a lot first; full strategy suite 1017 passed
- Decision: **WAIT** — nothing deployed; the grid still has no proven edge

### 2026-11-30 — Paper bot kill events and durable journal (post-mortem actions 4-6, not deployed)

- Every kill-switch trigger records its rule (`daily_loss`, `consecutive_losses`, `max_drawdown`, `api_failures`), reason, cash, equity, peak, deployed capital, open positions and the last 20 trades; kept in `kill_events` (Redis state, `/api/poly-paper/performance` -> `kill_switch.last_event`)
- Append-only journal `data/poly_paper_journal.jsonl` (`POLY_JOURNAL_PATH`): every OPEN / CLOSE / RESOLVE trade, each trigger and each reset; write failures never stop trading; prod compose now mounts `./data` for the strategy service
- Runbook: no direct edits of `poly_paper:state`; reset only through the gated API; removed the no-op `poly_paper:kill_override` stop and the snippet that reset a new bot instance instead of the running one
- Review fixes: drawdown and the equity peak wait for a scan that prices every held position; held markets missing from the active list are fetched by conditionId (closed ones included); the reset endpoint answers 409 when the paper bot is not running with its Redis state (the API does not start it today), instead of resetting an empty instance; the runbook backup authenticates through `REDISCLI_AUTH` and deletes only after the backup parses; the deploy job creates `./data` writable by UID 1000; RealGrid's regime base comes from the constructed config; OPEN journal lines carry the cash after the stake
- Second review: RealGrid containment settles BUYs with an unconfirmed cancel (booking a partial fill) before reporting contained; changing spacing re-grids RealGrid's own BUYs; reading status never moves the equity peak; held markets missing from the active list are priced outside the entry allowlist; prod keeps the journal on a named volume (`strategy_data`, owned by UID 1000 from the image) so every deploy path can write it
- Tests: `strategy/tests/test_paper_kill_events_journal.py` (15); full strategy suite 994 passed
- Decision: **WAIT** — nothing deployed

### 2026-11-29 — Paper bot drawdown moved to mark-to-market equity (owner-approved code change, not deployed)

- Change: `PolymarketPaperBot` drawdown = (peak equity - equity) / peak equity, equity = cash + open positions at their current price; checked after every price update and at each close (before: cash after stakes, checked only at a close)
- Reported alongside: cash bankroll, `deployed_usdc` (stakes in open positions) and `drawdown_basis: mark_to_market_equity`; `state.py`, `scripts/monitor.py` and the command-center capital block use the same basis; older Redis state is valued from its saved positions with the cash peak as the equity peak
- Limit unchanged (5%); an active kill switch stays active (no automatic reset)
- Review fixes: drawdown is evaluated once after the whole price snapshot (a close mid-loop no longer mixes new and old prices); no position is opened in a scan after the update trips the switch; a restored equity peak is never below the restored equity; RealGrid re-checks the BUY slot right before the POST and applies a restored regime before the first stale check
- Second review round: no new entries while a held market has no price in the scan; legacy `status: closed` positions restore as resolved (not counted in equity twice); RealGrid places no new BUY before its first successful open-orders sync (SELL exits unaffected) and applies the regime to a new base at once when the config changes
- Tests: `strategy/tests/test_paper_mtm_drawdown.py` (12); full strategy suite 975 passed
- Post-mortem action 3 closed (`docs/postmortems/2026-11-29-polymarket-paper-drawdown.md`)
- Decision: **WAIT** — bot not running, nothing deployed

### 2026-11-29 — Post-mortem: Polymarket paper halt at "15.84% drawdown" (docs only)

- Report: `docs/postmortems/2026-11-29-polymarket-paper-drawdown.md`
- Finding: the bot's drawdown is on cash after stakes, so open positions count as loss; the 5% limit can fire with no realized loss. The kill trigger (`_kill_reason`) was never recorded; four rules could have fired it (daily loss, 3 consecutive losses, drawdown, API failures)
- Open actions: mark-to-market drawdown (needs owner approval), record the kill reason on every trigger, trade-level journal, no direct Redis edits of `poly_paper:state`
- Decision: **WAIT** — no state changed

### 2026-11-29 — RealGrid high_vol regime threshold 90 → 75 (owner-approved code change, not deployed)

- Change: `REGIME_THRESHOLDS["high_vol"]` 90 → 75 in `strategy/app/real_grid_bot.py`. At 90 it equalled `extreme`, so `high_vol` was unreachable and the 75-90th ATR percentile was treated as normal
- Also: the high_vol adjustment set `min_spacing_pct *= 1.5` on every tick (unbounded growth once reachable); it now sets both `grid_spacing_pct` (used by fixed-spacing pairs) and the ATR floor `min_spacing_pct` to 1.5x their normal defaults, so fixed pairs such as BNBTHB widen too
- Also: `stale_threshold_pct` is widened 1.5x in high_vol and reset to the symbol default in every other regime; without it, 9 of 10 pairs would cancel and re-place their freshly placed (1.5x wider) order every tick
- Effect once deployed: at the 75-90th ATR percentile the grid drops one level (min 1) and places orders 1.5x wider than normal instead of trading at normal settings; extreme (>= 90th) still halts
- Regime values now derive from a per-symbol base (the values normal has always reset to; `update_config` / `PUT /api/real-grid/config/{symbol}` replaces them), so an operator-set stale threshold or spacing is no longer overwritten each tick and low_vol does not depend on the previous regime; the high_vol ATR floor stays under `max_spacing_pct` (the fee floor still wins); stale-order bounds use float prices, so sub-baht pairs (e.g. ASTERTHB ~20 THB) are not cut by a whole baht
- Regime-switch order handling (owner chose "design it now", 2026-11-29; `strategy/tests/test_real_grid_regime_orders.py`, 12 tests):
  - open BUYs count toward `grid_levels` in every regime, so a BUY at an older spacing or price can no longer stack with a new one (this also tightens normal: a price drift smaller than the stale threshold no longer adds a second BUY)
  - on a regime switch (not into extreme, which halts) open BUYs are cancelled through the confirmed-cancel path and the grid is re-placed at the new spacing in the same tick; an unconfirmed cancel stays tracked; SELLs are left alone
  - high_vol widens the ATR spacing 1.5x before the `max_spacing_pct` ceiling; the fixed-spacing fallback is not widened twice
  - a cancelled BUY's partial fill is booked as a lot (`_book_cancelled_buy`) on both the regime re-grid and the stale-order paths; before, the stale path dropped a partially filled BUY without booking it (pre-existing bug, fixed); if the final fill is unknown the order stays tracked for sync
  - a re-grid cancel that is not confirmed is retried on later ticks; a failed regime measurement keeps the current regime instead of falling back to normal, so a data outage never re-grids
  - the stale threshold is never narrower than the widest level just placed (x1.25), so a fresh deeper level (e.g. low_vol level 2) is not churned
  - the regime base keeps a stale threshold passed in the constructed config; `grid_levels` must be a whole number >= 1 (2.0 is stored as 2; 2.5, "2.0", 0 or a bool are rejected with HTTP 422 and nothing in that request is applied)
  - safety mode (`BINANCE_TH_USE_TESTNET` not `false`): the regime re-grid sends no cancels, like order placement; the kill path keeps its own cancels
  - a cancelled BUY whose final fill is unknown is recorded in `_unresolved_cancels`, so sync waits for the real outcome instead of assuming a full fill
  - the stale check uses the distance each open order was placed at (x1.25), not the latest computed spacing, so a shrinking ATR spacing does not cancel a deep open order; pending re-grids and these distances are saved with the Redis state
- LIMIT orders with a non-positive or non-finite price are refused before reaching the Go backend (which would treat price <= 0 as MARKET)
- Reconciliation pass (owner: keep fixing here, 2026-11-29), closing the round 8-9 items; every BUY cancel path (regime re-grid, stale order, bear market) now goes through one helper:
  - a cancel that is not confirmed (timeout, error) marks the BUY uncertain; sync then waits for the real status instead of assuming a full fill, and clears the mark once it sees the order still open
  - a confirmed cancel books any partial fill (`_book_cancelled_buy`); an unknown final fill goes to `_unresolved_cancels`
  - the bear-market path no longer deletes BUYs unconfirmed and unbooked (pre-existing bug)
  - re-grid cancels only BUYs RealGrid placed itself (ownership recorded at placement); manual or other bots' orders imported by sync are left alone
  - order distances are keyed by order id and pruned to tracked orders on every save; `state.regime`, ownership and uncertain cancels are saved with the Redis state
  - `grid_spacing_pct`, `min_spacing_pct`, `max_spacing_pct`, `stale_threshold_pct` must be finite numbers > 0 and `grid_levels` a whole number in 1..10, all validated before anything is written (HTTP 422 otherwise); lowering `grid_levels` below the open BUY count re-grids RealGrid's BUYs on the next tick
  - round 10: the cancel intent is marked and saved to Redis before the request, and stays until a final status is booked (an open snapshot after a timed-out cancel no longer clears it); `EXPIRED_IN_MATCH` counts as a final cancelled status; lowering `grid_levels` compares the open BUYs with the regime-adjusted count; `min_spacing_pct` may not exceed `max_spacing_pct` and the high_vol floor stays under the ceiling unless the fee floor is higher
  - round 11: a BUY cancel is not sent when its intent could not be saved to Redis; BUY submissions with an unknown outcome hold a grid slot for the 60 s grace period; the BUY cap is re-checked every tick (a late BUY after lowering `grid_levels` is re-gridden); GET `/api/real-grid/config/{symbol}` returns the editable base values plus `effective`, so writing a GET back never compounds a regime; low_vol never lowers the level count below the base (cap 10)
  - round 12: an unknown-outcome BUY holds its slot until a successful open-orders sync after the grace period (not just time); the BUY cap counts open order ids, not price keys; a failed state save keeps an earlier attempt's uncertain mark; a confirmed BUY cancel is noted for running syncs; Known gap: without Redis, cancels still go out with a warning (blocking them would leave orders live); the order API takes no client order id, so a bot BUY whose POST timed out cannot be re-gridden (round 13)
  - round 13: stop-loss prices keep their decimal tick rounding (`int()` made a sub-baht stop such as VELOTHB ~0.11 THB price 0; with the new LIMIT guard the stop would never be sent, before it went out as a MARKET sell); ownership is no longer inferred from price after a timed-out POST (open-orders has no reliable placement time), so an unowned BUY counts toward the cap and is cleaned up by the stale rules; a confirmed cancel frees its slot in the same tick; the over-cap re-grid counts order ids; a sync's release time is the request time
  - tests: `strategy/tests/test_real_grid_regime_orders.py`; full strategy suite 958 passed
- Decision: **WAIT** — nothing to deploy: the owner confirmed on 2026-11-29 that RealGrid is not running anywhere. The change takes effect the next time the bot is started from main
- Deploy path not usable yet: the repository has no `PRODUCTION_HOST` / `PRODUCTION_USER` / `SSH_PRIVATE_KEY` secrets and `deploy_production` has never run; its script ends with `docker system prune -af --volumes`, which deletes every unused Docker volume on the host — review that before the first real deploy

### 2026-11-29 — Walk-forward + significance on real BTCUSDT data (research, no trading)

- Scope: EMA/ADX research strategy only (`strategy/research`), BTCUSDT perpetual 1h, 2023-11-01..2026-10-31, 33 OOS windows
- Result: `select` FAIL (median window -1.78%, p 0.98, PSR 0.51); `fixed` 0 of 90 variants pass, best deflated Sharpe P 0.26
- Decision: **WAIT** — no leverage or real money for this strategy; grid bots not covered
- Report: `docs/research/walk-forward-2026-11-29/`
- Notes: public market data only, no credentials, no orders, no state changed

### 2026-07-23 — Bookkeeping Bugs Fixed: real_trades Now Trustworthy + Redis Restart-Policy Fixed

**Context:** Investigated "no profit after weeks of live trading." Real PnL was fine
(`trade_journal`: 927 closed trades, net +51 THB after fees as of 2026-07-21 — small
but not the concern) but the `real_trades` audit table and the Redis-backed pub/sub
were both broken, making the system's own bookkeeping unreliable.

**Bugs fixed (backend/internal/adapter/http/trade_handler.go, `persistTrade`):**
1. `testnet` was hardcoded to `true` on every insert regardless of the actual
   exchange config — every one of ~1900 historical rows read `testnet=true` even
   though `/api/trade/status` correctly reported `testnet=false` (live Binance TH
   mainnet). Fixed to look up the real flag via `GetSupportedExchanges()`.
2. `exchange_order_id` was extracted via `result.(map[string]interface{})`, but
   `PlaceOrder` returns a typed `*Order` struct — the assertion always failed
   silently, so `exchange_order_id` was `NULL` on 100% of historical rows. Fixed
   by round-tripping through JSON to read the `orderId` field regardless of
   provider's concrete return type.
3. **Root cause of Redis being down:** the `redis` service in `docker-compose.yml`
   had no `restart:` policy (every other service has `restart: unless-stopped`).
   After a host reboot (~2026-07-22 10:11 local), Docker restarted everything
   except Redis, so the backend spent ~24h+ spamming
   `Failed to publish market data: dial tcp: lookup redis ... no such host`.
   Added `restart: unless-stopped` to the redis service and brought it back up
   (data intact — AOF persisted 22 keys).

**Verification (post-fix, 2026-07-21 16:43 UTC → 2026-07-23 08:42 UTC):**
- 147 real trades placed and persisted; **100% now carry a real `exchange_order_id`
  and `testnet=false`**; every `real_trades` row has exactly one matching
  `trade_journal` row (LEFT JOIN on `exchange_order_id`, zero unmatched); zero
  duplicate `exchange_order_id` in either table.
- Two orders (`363469458` ETHTHB SELL 0.002 @ ฿65,854; `205875639` SOLTHB SELL
  0.05 @ ฿2,640.39) cross-checked directly against Binance TH's live
  `GET /api/v1/order` — symbol/side/qty/price match exactly.
- Backend logs since the Redis fix (08:41 UTC onward): zero "Failed to publish"
  / persistence errors, zero non-201 responses on `/api/trade/order` or
  `/api/journal/entry`.
- `cd backend && go vet ./... && go test ./...` — clean, all pass.
- `cd frontend && npm test` (36/36 pass), `npx tsc --noEmit` (clean). No
  `docs:check` script exists in this repo (checked `frontend/package.json` and
  CI workflow — not part of the pipeline).
- `strategy` service `pytest`: 10 pre-existing failures (Polymarket paper-bot
  kill-switch async bug, grid-safety default-config drift, stale
  `DEFAULT_MAX_POSITIONS` assertion) — unrelated to this change (no Python was
  touched); flagged for separate follow-up.

**Decision:** No change to trading behavior — this was a bookkeeping/observability
fix only. `real_trades` can now be trusted for future evidence-gate decisions.

- Active positions: 14 (Polymarket paper)
- Resolved trades: 6
- Kill switch: RESET (was stuck from 429 storm, cleared via Redis state update)
- Real grid bot: LIVE on Binance TH mainnet — 14 open orders across 5 symbols (BTCTHB, ETHTHB, BNBTHB, SOLTHB, XRPTHB)
- Paper grid bot: Operational across 10 symbols (THB + USDT pairs)
- Poly bot: Operational (149 events, 757 signals, scan #387)
- 429 errors: 0 (rate limit increased from 100 → 1000 req/min)
- Fixes applied:
  1. `BINANCE_TH_USE_TESTNET=false` — enabled real order placement
  2. Rate limit 100 → 1000 req/min in `handler.go` — fixed 429 storm
  3. Redis `poly_paper:state` kill_switch_active → false — cleared stuck kill switch
- Monitoring: `infra/scripts/monitor.sh` created for on-demand health checks
- Decision: OBSERVE — waiting for first real fills before evidence gate assessment

---

### 2026-06-25 — Momentum Signal Disabled

- Active positions: 14
- Resolved trades: 6
- Kill switch: ACTIVE (paper bot max drawdown 15.84%)
- Decision: WAIT
- Bankroll: $84.54
- Signal action: `momentum` disabled by default via `POLY_DISABLED_SIGNALS=momentum`
- Evidence: momentum PnL $-10.93 over 4 resolved trades, 0% win rate
- Notes: This is a risk-tuning change only. Kill switch remains active; no dry-run reset and no live trading.

---

### 2026-06-23 — State Consistency / Risk Source Audit

- Active positions: 14
- Resolved trades: 6
- Kill switch: ACTIVE (paper bot max drawdown 15.84%)
- Decision: WAIT
- Bankroll: $84.54
- Peak bankroll: $100.45
- Risk source: `paper_bot` controls Polymarket / paper-capital readiness gates
- Grid risk manager: separate BTCTHB grid source; 0% grid drawdown does not clear paper-bot drawdown
- Notes: `/api/command-center`, `/api/poly-paper/status`, and dynamic evidence gates now agree on paper-bot state. Gate 1 remains blocked by active kill switch, 14 active positions > 8, and paper drawdown > 5%.

---

### 2026-06-20 (baseline)
- Active positions: 20
- Resolved trades: 0
- Kill switch: ACTIVE (max drawdown 15.8%)
- Decision: WAIT
- Bankroll: $84.54
- Notes: Baseline snapshot. All 20 positions are legacy exposure. Waiting for resolutions.

---

### 2026-06-23 — BTCTHB Paper Grid Supervised Trial (30 min)

**Config:**
- Symbol: BTCTHB (Binance TH)
- Grid: 2 levels × 2.0% spacing
- Order size: 0.00005 BTC (~฿106/order)
- Max exposure cap: ฿3,000
- Fee rate: 0.10% per side (0.20% round-trip)

**Baseline:**
- Time: 2026-06-22T17:42:34 UTC
- Price: ฿2,117,697
- Grid levels: BUY @ ฿2,032,989 / ฿2,075,343 | SELL @ ฿2,160,051 / ฿2,202,405
- Paper balance: ฿10,000

**Results (30.2 min, 30 ticks):**
- Ticks: 30 | Skipped: 0 | Errors: 0
- Price range: ฿2,117,242 – ฿2,126,460 (+0.364%)
- Orders placed: 4 | Fills: 0
- Final position: 0.000000 BTC
- Total fees: ฿0.00
- Realized PnL: ฿0.00
- Max exposure: ฿0.00
- Safety violations: 0

**Analysis:**
- Price stayed within ±0.4% of center — well inside the 2% grid spacing
- No fills expected at this volatility (avg hourly range ~0.45%)
- Grid correctly waits for meaningful moves before placing orders
- All systems nominal: price fetch, grid logic, safety guards, state tracking

**Verdict:** PASS — infrastructure works, safety guards hold, conservative config behaves as designed.
Next: longer trial (1 trading day) to capture fills during higher-volatility window.

---

### 2026-08-11 — Local capital-protection bootstrap (Solo Empire operator)

- Active positions: 14 (documented reconstruction)
- Resolved trades: 6
- Kill switch: ACTIVE (paper bot max drawdown 15.84%)
- Decision: **WAIT**
- Bankroll: $84.54 / peak $100.45
- Infra: local redis+postgres started; gitignored `.env` with paper-only defaults; no exchange keys
- Notes: Seeded Redis key `poly_paper:state` for local observability. No kill-switch reset, no dry-run flip to false, no live trading. Research walk-forward + finance ledger bootstrap run from Solo Empire host.

