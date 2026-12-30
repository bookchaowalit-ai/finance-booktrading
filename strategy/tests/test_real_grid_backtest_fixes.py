"""RealGrid fixes from the 2026-12-20 grid backtest (docs/research/grid-backtest-2026-12-20).

1. The extreme regime pauses the grid instead of halting it for good: only
   RealGrid's own BUYs are cancelled, on mainnet, and stop-losses keep running.
2. The stop-loss runs before the bear filter ends the tick (after its cancels).
3. max_position caps held lots plus open and unknown-outcome BUYs.
4. A grid SELL sells one whole lot bought below its price after fees.
Plus, from review: a stop-loss chase re-places only after a confirmed cancel,
and the daily rebalance books partial BUY fills and skips the extreme pause.
"""

from unittest.mock import AsyncMock

import pytest

import app.real_grid_bot as real_grid_bot
from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState


@pytest.fixture(autouse=True)
def _mainnet(monkeypatch):
    """Exercise the mainnet path; every exchange call is mocked."""
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", True)


def _cfg(symbol="BNBTHB", **over):
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    kw = {k: v for k, v in defaults.items() if hasattr(RealGridConfig, k)}
    kw.update(over)
    return RealGridConfig(symbol=symbol, **kw)


def _bot(cfg):
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol=cfg.symbol)
    bot.states[cfg.symbol] = state
    return bot, state


def _tick_bot(cfg, regime, trend="neutral", price=10_000.0):
    """A bot whose _tick reaches the regime step with everything else mocked."""
    bot, state = _bot(cfg)
    bot._sync_open_orders = AsyncMock()
    bot._fetch_price = AsyncMock(return_value=price)
    bot._cancel_stale_orders = AsyncMock()
    bot._update_pnl = AsyncMock()
    bot._detect_regime = AsyncMock(return_value=regime)
    bot._reprice_on_regime_switch = AsyncMock()
    bot._detect_trend = AsyncMock(return_value=trend)
    bot._check_stop_loss = AsyncMock()
    bot._cancel_and_book_buy = AsyncMock(return_value=True)
    bot._place_grid_levels = AsyncMock()
    bot._save_state = AsyncMock()
    bot._rebalance_grid = AsyncMock()
    state.last_daily_reset = 1e18  # no daily rollover unless a test asks for one
    return bot, state


# 1. Extreme regime -----------------------------------------------------------


@pytest.mark.asyncio
async def test_extreme_regime_pauses_without_halting():
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    state.active_buys = {9_700.0: "b1"}
    bot._owned(cfg.symbol).add("b1")
    await bot._tick(cfg)
    assert state.halted is False
    bot._cancel_and_book_buy.assert_awaited_once_with(cfg, state, 9_700.0, "b1")
    bot._check_stop_loss.assert_awaited_once()
    bot._place_grid_levels.assert_not_awaited()


@pytest.mark.asyncio
async def test_extreme_pause_leaves_orders_realgrid_did_not_place():
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    state.active_buys = {9_700.0: "manual-1"}
    await bot._tick(cfg)
    bot._cancel_and_book_buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_extreme_pause_sends_no_cancel_in_safety_mode(monkeypatch):
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", False)
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    state.active_buys = {9_700.0: "b1"}
    bot._owned(cfg.symbol).add("b1")
    await bot._tick(cfg)
    bot._cancel_and_book_buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_grid_resumes_after_the_extreme_regime_leaves():
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    await bot._tick(cfg)
    bot._detect_regime = AsyncMock(return_value="normal")
    await bot._tick(cfg)
    assert state.halted is False
    bot._place_grid_levels.assert_awaited_once()


@pytest.mark.asyncio
async def test_daily_rebalance_skipped_during_the_extreme_pause():
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    state.regime = "extreme"
    state.last_daily_reset = 0.0  # due
    bot._webhook.send_daily_summary = AsyncMock()
    bot._send_comprehensive_digest = AsyncMock()
    await bot._tick(cfg)
    bot._rebalance_grid.assert_not_awaited()


@pytest.mark.asyncio
async def test_daily_rebalance_books_partial_buy_fills():
    cfg = _cfg()
    bot, state = _bot(cfg)
    state.active_buys = {9_700.0: "b1"}
    bot._cancel_and_book_buy = AsyncMock(return_value=True)
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._rebalance_grid(cfg, state)
    bot._cancel_and_book_buy.assert_awaited_once_with(cfg, state, 9_700.0, "b1")


# 2. Stop-loss and the bear filter --------------------------------------------


@pytest.mark.asyncio
async def test_stop_loss_runs_in_a_bear_market_after_its_cancels():
    cfg = _cfg()
    bot, _ = _tick_bot(cfg, "normal", trend="bearish")
    calls = []
    bot._handle_bear_market = AsyncMock(side_effect=lambda *a: calls.append("bear") or True)
    bot._check_stop_loss = AsyncMock(side_effect=lambda *a: calls.append("stop"))
    await bot._tick(cfg)
    assert calls == ["bear", "stop"]
    bot._place_grid_levels.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_loss_chase_waits_for_a_confirmed_cancel():
    cfg = _cfg(buy_only=False)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 10_000.0, cfg.order_size)
    state.stop_loss_triggered[10_000.0] = True
    state.stop_loss_orders[10_000.0] = 9_700.0
    state.active_sells = {9_700.0: "stop-1"}
    bot._cancel_order = AsyncMock(return_value=False)
    bot._place_grid_order = AsyncMock(return_value=True)
    await bot._check_stop_loss(cfg, state, 9_000.0)  # far below the resting stop
    bot._place_grid_order.assert_not_awaited()
    assert state.active_sells == {9_700.0: "stop-1"}
    assert state.stop_loss_orders[10_000.0] == 9_700.0


# 3. max_position --------------------------------------------------------------


def _order_bot(cfg):
    """A bot that reaches the BUY guards of _place_grid_order_inner."""
    bot, state = _bot(cfg)
    bot._can_place_buy = AsyncMock(return_value=True)
    bot._account_value_quote = AsyncMock(return_value=1_000_000.0)
    bot._risk.check_order_allowed = lambda **kw: (False, "stop here")
    return bot, state


@pytest.mark.asyncio
async def test_buy_blocked_at_max_position():
    cfg = _cfg(order_size=0.01, max_position=0.02)
    bot, state = _order_bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.01)
    state.active_buys = {9_500.0: "b1"}
    assert await bot._place_grid_order(cfg, state, "BUY", 9_400.0) is False
    bot._can_place_buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_outcome_buy_counts_toward_max_position():
    cfg = _cfg(order_size=0.01, max_position=0.02)
    bot, state = _order_bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.01)
    bot._uncertain_submissions.append({"symbol": cfg.symbol, "side": "BUY", "at": 0.0})
    assert await bot._place_grid_order(cfg, state, "BUY", 9_400.0) is False
    bot._can_place_buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_buy_allowed_under_max_position():
    cfg = _cfg(order_size=0.01, max_position=0.02)
    bot, state = _order_bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.01)
    await bot._place_grid_order(cfg, state, "BUY", 9_400.0)
    bot._can_place_buy.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("cap", [None, "0.02", 0, -1.0, float("nan"), True])
async def test_unusable_max_position_blocks_buys(cap):
    cfg = _cfg(order_size=0.01)
    cfg.max_position = cap
    bot, state = _order_bot(cfg)
    assert await bot._place_grid_order(cfg, state, "BUY", 9_400.0) is False
    bot._can_place_buy.assert_not_awaited()


# 4. Grid SELLs -----------------------------------------------------------------


def test_no_grid_sell_without_a_lot():
    cfg = _cfg()
    bot, state = _bot(cfg)
    assert bot._grid_sell_qty(state, 10_300.0) == 0.0


def test_no_grid_sell_when_the_matched_lot_is_not_above_cost_after_fees():
    cfg = _cfg(order_size=0.02)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.02)
    bot._add_to_lot(state, 10_290.0, 0.02)  # highest below: within the 0.2% round trip
    assert bot._grid_sell_qty(state, 10_300.0) == 0.0


def test_grid_sell_is_the_whole_matched_lot():
    cfg = _cfg(order_size=0.02)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.02)
    bot._add_to_lot(state, 11_000.0, 0.02)  # above the sell price: never matched
    assert bot._grid_sell_qty(state, 10_300.0) == pytest.approx(0.02)


def test_no_second_grid_sell_for_a_covered_lot():
    cfg = _cfg(order_size=0.02)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.02)
    state.active_sells = {10_600.0: "s1"}  # its match is the same lot
    assert bot._grid_sell_qty(state, 10_300.0) == 0.0


def test_no_grid_sell_under_the_minimum_notional():
    cfg = _cfg(order_size=0.02)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.005)  # 0.005 x 10,300 = 51.5 THB
    assert bot._grid_sell_qty(state, 10_300.0) == 0.0


@pytest.mark.asyncio
async def test_place_grid_levels_sells_the_matched_lot():
    cfg = _cfg(order_size=0.01, buy_only=False)
    bot, state = _bot(cfg)
    bot._last_sync_ok[cfg.symbol] = 0.0
    bot._place_grid_order = AsyncMock()
    state.active_buys = {9_700.0: "b1"}
    bot._add_to_lot(state, 9_000.0, 0.02)
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    sells = [c for c in bot._place_grid_order.await_args_list if c.args[2] == "SELL"]
    assert len(sells) == 1
    assert sells[0].kwargs["quantity"] == pytest.approx(0.02)
