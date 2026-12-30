"""An order the exchange cannot report on is never booked as filled."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState


@pytest.mark.asyncio
@pytest.mark.parametrize("order_id", ["42", ""])
async def test_missing_order_with_unknown_status_stays_tracked(order_id):
    config = RealGridConfig(symbol="BTCTHB")
    bot = RealGridBot(configs=[config])
    state = RealGridState(symbol="BTCTHB", active_buys={100.0: order_id}, active_sells={200.0: order_id})
    bot.states[config.symbol] = state
    listing = MagicMock(status_code=200)
    listing.json.return_value = {"orders": []}
    bot._http = MagicMock(get=AsyncMock(return_value=listing))
    bot._verify_fill = AsyncMock(return_value="unknown")
    bot._book_buy_fill = MagicMock()
    bot._realize_sell = AsyncMock()
    bot._journal = MagicMock(record_exit=AsyncMock())

    await bot._sync_open_orders(config, state)

    assert state.active_buys == {100.0: order_id}
    assert state.active_sells == {200.0: order_id}
    assert state.orders_filled == 0
    bot._book_buy_fill.assert_not_called()
    bot._realize_sell.assert_not_awaited()
    bot._journal.record_exit.assert_not_awaited()
