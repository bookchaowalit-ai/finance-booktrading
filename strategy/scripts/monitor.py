#!/usr/bin/env python3
"""
Polymarket Paper Bot — Daily Monitoring Report
Run: docker compose exec strategy python /app/scripts/monitor.py

Output matches strategy/RUNBOOK.md decision tree.
"""
import json
import redis
import os
import time
from datetime import datetime, timezone

MAX_POSITIONS = 8
MIN_RESOLVED_FOR_REVIEW = 10


def compute_signal_pnl(resolved):
    """Compute per-signal PnL from resolved positions using actual pnl field."""
    signal_pnl = {}
    signal_count = {}
    signal_wins = {}
    for p in resolved:
        signals = p.get('signals') or [p.get('signal_type', 'unknown')]
        pnl = p.get('pnl', 0.0)
        is_win = pnl > 0
        for sig in signals:
            signal_pnl[sig] = signal_pnl.get(sig, 0.0) + pnl
            signal_count[sig] = signal_count.get(sig, 0) + 1
            if is_win:
                signal_wins[sig] = signal_wins.get(sig, 0) + 1
    return signal_pnl, signal_count, signal_wins


def compute_decision(state):
    """
    Compute the daily monitor decision from Redis state.
    Pure function — no I/O, no Redis, no print.

    Returns: (decision, reason, next_trigger)
    """
    positions = state.get('positions', {})
    def _is_resolved(p):
        return p.get('resolved', False) or p.get('status') in ('resolved', 'closed')
    active = [p for p in positions.values() if not _is_resolved(p)]
    resolved = [p for p in positions.values() if _is_resolved(p)]

    ks_active = state.get('kill_switch_active', False)
    ks_reason = state.get('kill_reason', '')

    signal_pnl, _, _ = compute_signal_pnl(resolved)

    if ks_active:
        return ('WAIT',
                f'kill switch active — {ks_reason}',
                'Reset kill switch only after: positions ≤ 8 + per-signal PnL reviewed')
    elif len(active) > MAX_POSITIONS:
        return ('WAIT',
                f'active positions {len(active)} > {MAX_POSITIONS} limit',
                f'Active positions drop below {MAX_POSITIONS}')
    elif len(resolved) < MIN_RESOLVED_FOR_REVIEW:
        return ('WAIT',
                f'only {len(resolved)} resolved trades (need {MIN_RESOLVED_FOR_REVIEW}+ for signal review)',
                f'{MIN_RESOLVED_FOR_REVIEW - len(resolved)} more resolutions needed')
    elif signal_pnl:
        worst_sig = min(signal_pnl, key=signal_pnl.get)
        worst_pnl = signal_pnl[worst_sig]
        if worst_pnl < -5:
            return ('REVIEW_SIGNALS',
                    f'worst signal "{worst_sig}" at ${worst_pnl:+.2f} — consider disabling',
                    'Disable losing signal, then re-evaluate')
        else:
            return ('ENABLE_DRY_RUN',
                    'signal PnL acceptable — ready for dry-run validation',
                    'Set POLY_DRY_RUN=true, run 2-4 weeks')
    else:
        return ('EVALUATE',
                'resolved trades available but no PnL data — inspect manually',
                'Review resolved positions in Redis')


def main():
    r = redis.Redis(
        host='redis', port=6379,
        password=os.getenv('REDIS_PASSWORD', ''),
        decode_responses=True,
    )
    state = json.loads(r.get('poly_paper:state') or '{}')

    positions = state.get('positions', {})
    # Support both resolved boolean (current) and status string (legacy)
    def _is_resolved(p):
        return p.get('resolved', False) or p.get('status') in ('resolved', 'closed')
    active = [p for p in positions.values() if not _is_resolved(p)]
    resolved = [p for p in positions.values() if _is_resolved(p)]

    bankroll = state.get('bankroll', 100.0)
    peak = state.get('peak_bankroll', 100.0)
    initial = 100.0
    # Mark-to-market PnL: realized (resolved) + unrealized (active)
    realized_pnl = sum(p.get('pnl', 0.0) for p in resolved)
    unrealized_pnl = sum(p.get('pnl', 0.0) for p in active)
    pnl = realized_pnl + unrealized_pnl
    # Mark-to-market drawdown (cash + open positions at market), the same
    # basis as the bot's kill switch; inline so this script runs standalone.
    if state.get('equity') is not None:
        equity = float(state['equity'])
    else:
        equity = bankroll + sum(
            float(p.get('shares', 0) or 0) * float(p.get('current_price', 0) or 0) for p in active
        )
    peak_equity = float(state.get('peak_equity', peak) or peak)
    peak_equity = max(peak_equity, equity)
    dd_pct = ((peak_equity - equity) / peak_equity) * 100 if peak_equity > 0 else 0

    ks_active = state.get('kill_switch_active', False)
    ks_reason = state.get('kill_reason', '')
    consec = state.get('_consecutive_losses', state.get('consecutive_losses', 0))
    daily_pnl = state.get('_daily_pnl', state.get('daily_pnl', 0.0))

    # Oldest active position age
    now = time.time()
    oldest_age_days = 0
    oldest_question = ''
    for p in active:
        entry = p.get('entry_time', 0)
        if entry:
            age = (now - entry) / 86400
            if age > oldest_age_days:
                oldest_age_days = age
                oldest_question = p.get('question', '?')[:50]

    signal_pnl, signal_count, signal_wins = compute_signal_pnl(resolved)
    disabled_signals = set(state.get('disabled_signal_types', []))

    decision, reason, next_trigger = compute_decision(state)

    # ── Report ──────────────────────────────────────────────────────────────────
    print()
    print('┌─────────────────────────────────────────────────────────────┐')
    print('│   Polymarket Paper Bot — Daily Monitor                      │')
    print('└─────────────────────────────────────────────────────────────┘')
    print(f'  Date:              {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}')
    print()

    # Decision block
    print(f'  Decision:          {decision}')
    print(f'  Reason:            {reason}')
    print(f'  Next trigger:      {next_trigger}')
    print()
    print('  ── Portfolio ──────────────────────────────────────────────')
    print(f'  Active positions:  {len(active)}')
    print(f'  Resolved trades:   {len(resolved)}')
    print(f'  Bankroll:          ${bankroll:.2f}')
    print(f'  Total PnL:         ${pnl:+.2f}  (from $100 initial)')
    print(f'  Drawdown:          {dd_pct:.1f}%')
    print()

    # Kill switch
    ks_display = f'ACTIVE — {ks_reason}' if ks_active else 'OFF'
    print('  ── Safety ────────────────────────────────────────────────')
    print(f'  Kill switch:       {ks_display}')
    print(f'  Consec losses:     {consec}')
    print(f'  Daily PnL:         ${daily_pnl:+.2f}')
    print()

    # Oldest position
    if active:
        print('  ── Oldest Open Position ─────────────────────────────────')
        print(f'  Age:               {oldest_age_days:.1f} days')
        print(f'  Question:          {oldest_question}')
        print()

    # Per-signal PnL
    print('  ── Per-Signal PnL (resolved) ─────────────────────────────')
    if signal_pnl:
        for sig, pnl_s in sorted(signal_pnl.items(), key=lambda x: x[1]):
            cnt = signal_count.get(sig, 0)
            wins = signal_wins.get(sig, 0)
            wr = (wins / cnt * 100) if cnt > 0 else 0
            if sig in disabled_signals:
                flag = '  ← DISABLED'
            else:
                flag = '  ← DISABLE' if pnl_s < -5 else ''
            print(f'    {sig:22s}  ${pnl_s:+7.2f}  ({cnt} trades, {wr:.0f}% WR){flag}')
    else:
        print('    (no resolved trades yet)')
    print()
    print('  ───────────────────────────────────────────────────────────')
    print(f'  See strategy/RUNBOOK.md for full decision tree')
    print('  ───────────────────────────────────────────────────────────')
    print()


if __name__ == '__main__':
    main()
