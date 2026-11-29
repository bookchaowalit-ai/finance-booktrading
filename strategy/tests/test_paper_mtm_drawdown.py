"""Paper bot drawdown on mark-to-market equity (post-mortem action 3, CR-25-10).

Equity = cash + open positions at market (shares x current price). The cash
figure no longer counts stakes in open positions as a loss.
"""

import time

import pytest

from app.polymarket.paper_bot import MAX_DRAWDOWN_PCT, PaperPosition, PolymarketPaperBot
from app.polymarket.state import summarize_paper_state


def _pos(pid, size=5.0, entry=0.5, current=0.5, resolved=False, pnl=0.0):
    return PaperPosition(
        position_id=pid,
        market_id=f"m_{pid}",
        question="q?",
        side="YES",
        entry_price=entry,
        current_price=current,
        size_usdc=size,
        shares=size / entry,
        entry_time=time.time() - 60,
        last_update_time=time.time(),
        resolved=resolved,
        pnl=pnl,
    )


def _bot(bankroll=100.0):
    bot = PolymarketPaperBot()
    bot.bankroll = bankroll
    bot.peak_bankroll = bankroll
    bot.peak_equity = bankroll
    bot.positions = {}
    return bot


def test_open_stakes_are_not_a_drawdown():
    bot = _bot()
    for i in range(4):  # $20 deployed at entry price: no loss at all
        bot.positions[f"p{i}"] = _pos(f"p{i}")
        bot.bankroll -= 5.0
    assert bot.equity() == pytest.approx(100.0)
    assert bot.deployed_usdc() == pytest.approx(20.0)
    assert bot.drawdown() == pytest.approx(0.0)
    bot._check_drawdown()
    assert bot._kill_switch_active is False


def test_open_losses_count_and_can_trigger_the_kill_switch():
    bot = _bot()
    for i in range(4):
        bot.positions[f"p{i}"] = _pos(f"p{i}", current=0.35)  # each -30%: equity 94
        bot.bankroll -= 5.0
    assert bot.equity() == pytest.approx(80.0 + 4 * 10.0 * 0.35)
    assert bot.drawdown() == pytest.approx((100.0 - bot.equity()) / 100.0)
    bot._check_drawdown()
    assert bot._kill_switch_active is True
    assert "mark-to-market" in bot._kill_reason


def test_peak_equity_tracks_gains_on_open_positions():
    bot = _bot()
    bot.positions["p"] = _pos("p", current=0.6)
    bot.bankroll -= 5.0
    bot._update_peak_equity()
    assert bot.peak_equity == pytest.approx(95.0 + 6.0)


def test_reset_starts_from_current_equity():
    bot = _bot()
    bot.positions["p"] = _pos("p", current=0.3)
    bot.bankroll -= 5.0
    bot.reset_kill_switch()
    assert bot.peak_equity == pytest.approx(bot.equity())
    assert bot.drawdown() == pytest.approx(0.0)


def test_resolved_positions_are_not_counted_as_open():
    bot = _bot()
    bot.positions["r"] = _pos("r", resolved=True, current=1.0)
    assert bot.equity() == pytest.approx(100.0)


def test_status_reports_equity_drawdown_and_deployed():
    bot = _bot()
    bot.positions["p"] = _pos("p", current=0.45)
    bot.bankroll -= 5.0
    b = bot.get_performance()["bankroll"]
    assert b["equity"] == pytest.approx(round(bot.equity(), 2))
    assert b["deployed_usdc"] == pytest.approx(5.0)
    assert b["drawdown_pct"] == pytest.approx(round(bot.drawdown() * 100, 1))
    assert b["drawdown_basis"] == "mark_to_market_equity"


def test_persisted_state_summary_uses_equity():
    state = {
        "bankroll": 80.0,
        "peak_bankroll": 100.0,
        "positions": {
            f"p{i}": {"resolved": False, "shares": 10.0, "current_price": 0.5, "size_usdc": 5.0, "pnl": 0.0}
            for i in range(4)
        },
    }
    s = summarize_paper_state(state)
    assert s["equity"] == pytest.approx(100.0)
    assert s["peak_equity"] == pytest.approx(100.0)  # legacy state: peak_bankroll
    assert s["drawdown_pct"] == pytest.approx(0.0)
    assert s["deployed_usdc"] == pytest.approx(20.0)
    state["equity"], state["peak_equity"] = 90.0, 100.0  # saved by the bot
    s = summarize_paper_state(state)
    assert s["drawdown_pct"] == pytest.approx(10.0)


def test_limit_constant_is_unchanged():
    assert MAX_DRAWDOWN_PCT == pytest.approx(0.05)
