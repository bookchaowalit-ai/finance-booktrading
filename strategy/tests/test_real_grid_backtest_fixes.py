"""RealGrid fixes from the 2026-12-20 grid backtest (docs/research/grid-backtest-2026-12-20).

1. The extreme regime pauses the grid instead of halting it for good.
2. The stop-loss runs before the bear filter ends the tick.
3. max_position caps held lots plus open BUYs.
4. A grid SELL only closes lots it can sell above cost after fees.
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
    return bot, state


@pytest.mark.asyncio
async def test_extreme_regime_pauses_without_halting():
    cfg = _cfg()
    bot, state = _tick_bot(cfg, "extreme")
    state.active_buys = {9_700.0: "b1"}
    await bot._tick(cfg)
    assert state.halted is False
    bot._cancel_and_book_buy.assert_awaited_once_with(cfg, state, 9_700.0, "b1")
    bot._check_stop_loss.assert_awaited_once()
    bot._place_grid_levels.assert_not_awaited()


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
async def test_stop_loss_runs_in_a_bear_market():
    cfg = _cfg()
    bot, _ = _tick_bot(cfg, "normal", trend="bearish")
    await bot._tick(cfg)
    bot._check_stop_loss.assert_awaited_once()
    bot._place_grid_levels.assert_not_awaited()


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
async def test_buy_allowed_under_max_position():
    cfg = _cfg(order_size=0.01, max_position=0.02)
    bot, state = _order_bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.01)
    await bot._place_grid_order(cfg, state, "BUY", 9_400.0)
    bot._can_place_buy.assert_awaited_once()


def test_no_grid_sell_without_a_lot():
    cfg = _cfg()
    bot, state = _bot(cfg)
    assert bot._profitable_sell_qty(cfg, state, 10_300.0) == 0.0


def test_no_grid_sell_below_lot_cost_after_fees():
    cfg = _cfg()
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 10_290.0, cfg.order_size)  # within the 0.2% round trip
    assert bot._profitable_sell_qty(cfg, state, 10_300.0) == 0.0
    bot._add_to_lot(state, 11_000.0, cfg.order_size)  # above the sell price
    assert bot._profitable_sell_qty(cfg, state, 10_300.0) == 0.0


def test_grid_sell_sized_to_profitable_lots_minus_open_sells():
    cfg = _cfg(order_size=0.01)
    bot, state = _bot(cfg)
    bot._add_to_lot(state, 9_000.0, 0.01)
    assert bot._profitable_sell_qty(cfg, state, 10_300.0) == pytest.approx(0.01)
    state.active_sells = {10_600.0: "s1"}  # already covers that lot
    assert bot._profitable_sell_qty(cfg, state, 10_300.0) == 0.0


@pytest.mark.asyncio
async def test_place_grid_levels_passes_the_profitable_quantity():
    cfg = _cfg(order_size=0.01, buy_only=False)
    bot, state = _bot(cfg)
    bot._last_sync_ok[cfg.symbol] = 0.0
    bot._place_grid_order = AsyncMock()
    state.active_buys = {9_700.0: "b1"}
    bot._add_to_lot(state, 9_000.0, 0.004)  # partly filled lot
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    sells = [c for c in bot._place_grid_order.await_args_list if c.args[2] == "SELL"]
    assert len(sells) == 1
    assert sells[0].kwargs["quantity"] == pytest.approx(0.004)
