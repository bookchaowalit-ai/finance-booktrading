"""The strategy bots do not sell coins the Go bot holds (no network)."""

import asyncio
import math
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.go_bot_coins import held_by_go_bot
from app.real_grid_bot import RealGridBot, RealGridConfig

HELD = {
    "exchange": "binance_th",
    "held_coins": [
        {"symbol": "BTCTHB", "exchange": "binance_th", "quantity": 1.0},
        {"symbol": "BTCUSDT", "quantity": 0.5},
        {"symbol": "BTCUSDT", "exchange": "binance", "quantity": 7.0},
        {"symbol": "ETHTHB", "exchange": "binance_th", "quantity": 9.0},
    ],
}


def _http(status=200, payload=None):
    response = httpx.Response(status, json=payload or {}, request=httpx.Request("GET", "http://backend"))
    return MagicMock(get=AsyncMock(return_value=response), post=AsyncMock(return_value=response))


@pytest.mark.parametrize(
    "status, payload, want",
    [(200, HELD, 1.5), (200, {}, 0.0), (200, {"held_unknown": True}, math.inf), (502, {}, math.inf)],
)
def test_held_by_go_bot(status, payload, want):
    assert asyncio.run(held_by_go_bot(_http(status, payload), "http://backend", "BTC")) == want


@pytest.mark.parametrize(
    "free, own_lot, want",
    [(1.5, False, False), (2.0, False, False), (2.5, False, True), (1.0, True, True), (0.5, True, False)],
)
def test_grid_sell_leaves_the_go_bots_coins(free, own_lot, want):
    bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
    bot._http = _http(200, HELD)
    bot._fetch_balances = AsyncMock(return_value={"BTC": free})
    assert asyncio.run(bot._can_place_sell("BTCTHB", 1.0, own_lot=own_lot)) is want
