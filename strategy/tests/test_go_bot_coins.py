"""The strategy bots do not sell coins the Go bot holds (no network)."""

import asyncio
import math
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.go_bot_coins import held_by_go_bot, pinned
from app.real_grid_bot import RealGridBot, RealGridConfig

HELD = {
    "exchange": "binance_th",
    "held_coins": [
        {"symbol": "BTCTHB", "exchange": "binance_th", "quantity": 0.75, "buying": 0.25},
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
    "free, own_lot, status, want",
    [
        (2.25, False, 200, False),
        (2.5, False, 200, True),
        (2.0, True, 200, False),
        (2.25, True, 200, True),  # an open buy of the Go bot does not hold up a stop
        (9.0, False, 502, False),
        (1.0, True, 502, True),
        (0.5, True, 502, False),
    ],
)
def test_grid_sell_leaves_the_go_bots_coins(free, own_lot, status, want):
    bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
    bot._http = _http(status, HELD)
    bot._fetch_balances = AsyncMock(return_value={"BTC": free})
    assert asyncio.run(bot._can_place_sell("BTCTHB", 1.0, own_lot=own_lot)) is want


@pytest.mark.parametrize("locked, want", [(0.5, 0.25), (9.0, 0.25), (0.0, 0.75), (0.2, 0.55)])
def test_coins_of_an_open_go_sell_count_once_they_are_unlocked(locked, want):
    payload = {"held_coins": [{"symbol": "BTCTHB", "quantity": 0.75, "selling": 0.5}]}
    got = asyncio.run(held_by_go_bot(_http(200, payload), "http://backend", "BTC", locked))
    assert got == pytest.approx(want)


def test_the_coins_and_the_order_follow_the_account_of_the_balance():
    # The exchange was switched after the balance was read.
    payload = {"exchange": "bitkub", "held_coins": [{"symbol": "BTCTHB", "exchange": "binance_th", "quantity": 1.0}]}
    assert asyncio.run(held_by_go_bot(_http(200, payload), "http://backend", "BTC", account="binance_th:ab12cd")) == 1.0
    assert pinned({"side": "SELL"}, "binance_th:ab12cd") == {"side": "SELL", "account": "binance_th:ab12cd"}
    assert pinned({"side": "SELL"}, None) == {"side": "SELL"}


def test_grid_remembers_the_account_of_each_symbols_balance():
    bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
    bot._http = _http(200, {"account": "binance_th:ab12cd", "balances": [{"currency": "BTC", "free": 5, "locked": 0}]})
    assert asyncio.run(bot._can_place_sell("BTCTHB", 1.0)) is True
    assert bot._order_account["BTCTHB"] == "binance_th:ab12cd"


def test_no_coin_is_the_go_bots_on_a_separate_account():
    # Its status is not even read: a backend hiccup must not stop these bots.
    assert asyncio.run(held_by_go_bot(_http(500, {}), "http://backend", "BTC", separate=True)) == 0.0


def test_grid_sells_freely_only_when_the_account_is_proven_separate():
    balances = {"account": "binance_th:ab12cd", "balances": [{"currency": "BTC", "free": 1, "locked": 0}]}
    status = {"exchange": "binance_th", "held_coins": [{"symbol": "BTCTHB", "exchange": "binance_th", "quantity": 1.0}]}
    for separate, sells in ((True, True), (False, False), (None, False)):
        bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
        bot._http = _http(200, {**status, **balances, "separate": separate})
        assert asyncio.run(bot._can_place_sell("BTCTHB", 1.0)) is sells
