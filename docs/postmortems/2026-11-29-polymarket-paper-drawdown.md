# Post-mortem: Polymarket paper bot halted at "15.84% drawdown"

- Date written: 2026-11-29 (blameless; written months after the events from the records that exist)
- Scope: the Polymarket paper bot (`strategy/app/polymarket/paper_bot.py`), paper money only. No real money
  was at risk and no live order was placed by this bot.
- Factor registry: `CR-25-10` (post-mortem after kill-switch events).
- Sources: `docs/EVIDENCE_LOG.md` (2026-06-20 to 2026-08-11), `strategy/RUNBOOK.md`, the bot code at
  origin/main, and git history (which starts on 2026-06-22). No trade-level journal or Redis dump from the
  period is in the repository.

## Summary

The paper bot's kill switch was found active on 2026-06-20 with bankroll $84.54 against a peak of $100.45,
recorded since as a "15.84% drawdown". The investigation shows that this number is **not a measured loss**:
the bot's drawdown counts cash tied up in open positions as if it were lost, and the event that actually
tripped the switch was never recorded. The realized losses that are on record (momentum signal, -$10.93 over
4 trades) are real and were acted on. The halt was the safety control working; the record of *why* it fired
is what failed.

## Impact

- Paper trading halted from at least 2026-06-20; readiness Gate 1 blocked (kill switch active, 14-20 open
  positions above the cap of 8, drawdown above 5%).
- No real money involved. The decision has stayed **WAIT** (`docs/EVIDENCE_LOG.md`).

## Timeline (UTC, from the evidence log)

| Date | Event |
|---|---|
| before 2026-06-20 | Bot trades on paper; 20 positions opened (later called "legacy exposure"). This period predates the repository's git history. |
| 2026-06-20 | Baseline: kill switch ACTIVE, "max drawdown 15.8%", bankroll $84.54, 20 open positions, 0 resolved. |
| 2026-06-22 | First commits in this repository add the drawdown limit (`MAX_DRAWDOWN_PCT` 5%), the position cap (8) and the API-failure halt. |
| 2026-06-23 | Risk-source audit: 14 open, 6 resolved, bankroll $84.54, peak $100.45; dashboard and gates aligned on the paper-bot state. |
| 2026-06-25 | `momentum` signal disabled: -$10.93 over 4 resolved trades, 0% win rate. |
| 2026-07-23 | Kill switch "stuck from 429 storm" cleared by editing Redis `poly_paper:state` directly, outside the gated reset API. |
| 2026-08-11 | Local bootstrap seeds `poly_paper:state` from the documented values (kill switch ACTIVE, 15.84%): a reconstruction, not a measurement. |

## What the 15.84% actually measures

`(peak_bankroll - bankroll) / peak_bankroll` with `bankroll` debited by each position's stake when it
**opens** (`self.bankroll -= size`) and credited only when it closes. Open positions are not marked to market.
So at any moment the "drawdown" is

    (peak - (cash after stakes)) / peak  =  realized losses + stakes still in open positions

With 14-20 positions open, the stakes alone are a large share of a $100 bankroll (positions are $1-$10 each,
up to 10% of bankroll). The 5% limit can therefore fire with **no loss at all**, as soon as enough capital is
deployed and any position closes (the check runs only on close). $100.45 - $84.54 = $15.91 is realized P&L
plus open stakes together; the records do not hold enough to split them.

The numbers on record are also not fully consistent: 20 open positions on 2026-06-20 with 0 resolved and a
$1 minimum stake would put cash at or below $80, not $84.54. Either some positions had been closed before
resolution (`_close_position` credits the bankroll as well as `_resolve_position`), or the baseline figures are
partly reconstructed.

## Contributing factors

1. **Measurement**: drawdown on cash, not on mark-to-market equity (above). The kill switch could not tell
   deployed capital from losses.
2. **Unrecorded trigger**: four rules can trip the switch: daily loss $5, 3 consecutive losses, 5% drawdown,
   3 consecutive API failures. `_kill_reason` was never written to the evidence log. Momentum's 4 straight
   losses alone exceed the consecutive-loss limit, and the 2026-07-23 entry says the switch was "stuck from a
   429 storm", which is the API-failure rule. The "15.84%" may be the reading at the time, not the cause.
3. **Exposure before caps**: 20 positions were open before the 8-position cap and the per-signal cap (4)
   existed; they stayed as legacy exposure.
4. **Weak signal**: `momentum` lost on every resolved trade before it was disabled.
5. **Governance**: the 2026-07-23 reset was a direct Redis edit. Since then the reset API requires a
   configured token and fails closed (`CR-25-11`), but nothing stops a direct Redis write.
6. **Missing data**: no trade-level journal, Redis snapshot or kill event from the period is preserved, so
   this post-mortem cannot replay the event.

## What went well

- The halt held: no further paper risk was taken after it fired, and no live trading followed.
- The weak signal was found from per-signal P&L and disabled with evidence.
- The dashboard, status API and readiness gates were aligned on one source of truth (2026-06-23).

## Action items

| # | Action | Status |
|---|---|---|
| 1 | Disable the losing `momentum` signal | Done 2026-06-25 (`POLY_DISABLED_SIGNALS=momentum`) |
| 2 | Gate the kill-switch reset (configured token, fails closed, tested) | Done (`CR-25-11`, `strategy/tests/test_safety_reset_auth.py`) |
| 3 | Compute drawdown on mark-to-market equity (cash + open positions at market), keep the cash figure as "deployed capital" | Done 2026-11-29 with owner approval (`strategy/tests/test_paper_mtm_drawdown.py`); also checked after every price update, not only at a close |
| 4 | Record the kill reason, time, bankroll, equity and open positions as an evidence-log entry whenever the switch fires | Done 2026-11-30: every trigger stores rule, reason, cash, equity, peak, deployed, open positions and the last 20 trades (`kill_events`, in the Redis state and `/api/poly-paper/performance`), tests `strategy/tests/test_paper_kill_events_journal.py` |
| 5 | Keep a trade-level journal (open, close, resolve, P&L, signal) that survives restarts, so a halt can be replayed | Done 2026-11-30: append-only `data/poly_paper_journal.jsonl` (`POLY_JOURNAL_PATH`), mounted in dev and prod compose |
| 6 | Forbid direct Redis edits of `poly_paper:state` in the runbook; resets only through the API with the evidence checklist | Done 2026-11-30 (`strategy/RUNBOOK.md`; the no-op `kill_override` key and the reset-a-new-instance snippet are gone) |
| 7 | Run the next post-mortem within a week of a kill-switch event, from this template | Process |

## Template for the next kill-switch event

Copy this file's headings. Fill, within a week: trigger rule and `_kill_reason`; bankroll, peak and
mark-to-market equity at the time; open positions with stakes; last 20 trades with signals; timeline; what
the number measures; contributing factors; action items with status.
