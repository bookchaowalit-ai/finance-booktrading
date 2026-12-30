"""An order the exchange cannot report on is never booked as filled."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState


@pytest.mark.asyncio
async def test_missing_order_with_unknown_status_stays_tracked():
    order_id = "42"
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


def _bot_with_nameless_orders(listing):
    config = RealGridConfig(symbol="BTCTHB")
    bot = RealGridBot(configs=[config])
    state = RealGridState(symbol="BTCTHB", active_buys={100.0: ""}, active_sells={200.0: ""})
    bot.states[config.symbol] = state
    bot._http = MagicMock(get=AsyncMock(return_value=listing))
    bot._verify_fill = AsyncMock(return_value="unknown")
    bot._book_buy_fill = MagicMock()
    bot._realize_sell = AsyncMock()
    return bot, config, state


@pytest.mark.asyncio
async def test_saved_orders_without_an_id_take_the_id_of_the_open_order():
    listing = MagicMock(status_code=200)
    listing.json.return_value = {"orders": [
        {"orderId": 8, "price": "200", "side": "SELL", "status": "NEW", "time": 1},
    ]}
    bot, config, state = _bot_with_nameless_orders(listing)

    await bot._sync_open_orders(config, state)

    assert state.active_buys == {}
    assert state.active_sells == {200.0: "8"}
    bot._book_buy_fill.assert_not_called()
    bot._realize_sell.assert_not_awaited()


@pytest.mark.asyncio
async def test_saved_orders_without_an_id_keep_their_place_until_the_list_is_read():
    bot, config, state = _bot_with_nameless_orders(MagicMock(status_code=502))

    await bot._sync_open_orders(config, state)

    assert state.active_buys == {100.0: ""}
    assert state.active_sells == {200.0: ""}
