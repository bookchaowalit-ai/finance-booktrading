"""The strategy bots do not sell coins the Go bot holds (no network)."""

import asyncio
import importlib
import json
import math
import time
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.go_bot_coins import held_by_go_bot, left_positions, pinned
from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState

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


def test_only_coins_bought_with_the_other_accounts_keys_are_elsewhere():
    held = {"symbol": "BTCTHB", "exchange": "binance_th", "quantity": 1.0}
    for keys, here in (("main01", 0.0), ("old001", 1.0), ("", 1.0)):
        status = {"exchange": "binance_th", "held_coins": [{**held, "keys": keys}]}
        assert asyncio.run(held_by_go_bot(_http(200, status), "http://backend", "BTC", other_keys=["old", "main01"])) == here


def test_grid_sells_freely_only_when_the_account_is_proven_separate():
    balances = {"account": "binance_th:ab12cd", "balances": [{"currency": "BTC", "free": 1, "locked": 0}]}
    status = {"exchange": "binance_th", "held_coins": [{"symbol": "BTCTHB", "exchange": "binance_th", "keys": "main01", "quantity": 1.0}]}
    for other_keys, sells in ((["main01"], True), ([], False), (None, False)):
        bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
        bot._http = _http(200, {**status, **balances, "other_keys": other_keys})
        assert asyncio.run(bot._can_place_sell("BTCTHB", 1.0)) is sells


def _still_grid():
    bot = RealGridBot(configs=[RealGridConfig(symbol="BTCTHB", order_size=1.0)])
    bot.states["BTCTHB"] = state = RealGridState(symbol="BTCTHB")
    bot._enabled = False
    bot._redis = AsyncMock()
    bot._redis.keys = AsyncMock(return_value=[])
    return bot, state


def test_account_change_names_what_is_in_the_way():
    bot, state = _still_grid()
    ask = lambda: asyncio.run(bot.account_change())
    assert len(ask()["orders"]) == 1, "no kill has confirmed that every order is closed"
    bot._last_kill_contained = True
    assert ask() == {"busy": [], "orders": [], "holding": []}
    state.filled_buy_prices[100] = 0
    assert ask() == {"busy": [], "orders": [], "holding": ["grid BTCTHB"]}
    state.active_sells[110] = "5"
    bot._uncertain_submissions.append({"symbol": "BTCTHB", "side": "BUY", "price": 1.0, "at": 0})
    assert len(ask()["orders"]) == 2


def test_what_the_owner_settled_is_not_traded_on_the_next_account():
    bot, state = _still_grid()
    state.filled_buy_prices[100] = 0
    state.lot_qty[100] = 0.5
    state.stop_loss_orders[100] = 90.0
    state.active_sells[110] = "5"
    bot._uncertain_submissions.append({"symbol": "BTCTHB", "side": "BUY", "price": 1.0, "at": 0})
    bot._enabled = True
    asyncio.run(bot.account_change(orders_closed=True, coins_sold=True))
    assert state.active_sells and state.filled_buy_prices, "nothing is forgotten under a running grid"
    bot._enabled = False
    assert asyncio.run(bot.account_change(orders_closed=True)) == {"busy": [], "orders": [], "holding": ["grid BTCTHB"]}
    assert asyncio.run(bot.account_change(coins_sold=True)) == {"busy": [], "orders": [], "holding": []}
    assert not (state.lot_qty or state.stop_loss_orders)


def test_what_was_settled_must_be_saved_before_the_account_changes():
    bot, state = _still_grid()
    state.filled_buy_prices[100] = 0
    bot._save_state = AsyncMock(return_value=False)
    for _ in range(2):  # asked again without the owner's word: still not saved
        assert asyncio.run(bot.account_change(orders_closed=True, coins_sold=True))["busy"]
        assert asyncio.run(bot.account_change())["busy"]


def test_lots_that_could_not_be_read_are_neither_overwritten_nor_taken_for_none():
    bot, state = _still_grid()
    bot._last_kill_contained = True
    bot._redis.get = AsyncMock(side_effect=ConnectionError("down"))
    assert asyncio.run(bot._load_state("BTCTHB")) is False
    assert asyncio.run(bot.account_change(orders_closed=True))["busy"]
    assert asyncio.run(bot._save_state("BTCTHB")) is False
    bot._redis.set.assert_not_called()
    bot._redis.get = AsyncMock(return_value='{"filled_buy_prices": {"100.0": 0}, "lot_qty": {"100.0": 0.5}}')
    assert asyncio.run(bot._load_state("BTCTHB")) is True
    assert asyncio.run(bot.account_change(orders_closed=True)) == {"busy": [], "orders": [], "holding": ["grid BTCTHB"]}


def test_coins_of_a_symbol_no_longer_traded_are_not_forgotten():
    bot, _ = _still_grid()
    bot._last_kill_contained = True
    saved = {"real_grid:ETHTHB:state": json.dumps({"filled_buy_prices": {"100.0": 0}, "active_sells": {"110.0": "5"}, "cumulative_pnl": 7})}
    bot._redis.keys = AsyncMock(side_effect=lambda pattern: [k.encode() for k in saved])
    bot._redis.get = AsyncMock(side_effect=lambda key: saved[key.decode() if isinstance(key, bytes) else key])
    bot._redis.set = AsyncMock(side_effect=lambda key, value: saved.__setitem__(key.decode() if isinstance(key, bytes) else key, value))
    use = asyncio.run(bot.account_change())
    assert len(use["orders"]) == 1 and use["holding"] == ["grid ETHTHB (no longer traded)"]
    assert asyncio.run(bot.account_change(orders_closed=True, coins_sold=True)) == {"busy": [], "orders": [], "holding": []}
    left = json.loads(saved["real_grid:ETHTHB:state"])
    assert left == {"filled_buy_prices": {}, "active_sells": {}, "cumulative_pnl": 7}
    bot._redis.keys = AsyncMock(side_effect=ConnectionError("down"))
    assert asyncio.run(bot.account_change())["busy"]


@pytest.mark.parametrize("bot, saved", [
    ("trend", {b"position_base": b"0.5"}),
    ("dca", {"total_bought_base": "0.5", "total_sold_base": "0.1"}),
])
def test_dca_and_trend_coins_of_a_symbol_no_longer_traded(bot, saved):
    redis = MagicMock(keys=AsyncMock(return_value=[f"{bot}_bot:ETHTHB:state"]), hset=AsyncMock())
    redis.hgetall = AsyncMock(return_value=saved)
    assert asyncio.run(left_positions(redis, bot, {"ETHTHB"}, False)) == []
    assert asyncio.run(left_positions(redis, bot, set(), False)) == [f"{bot} ETHTHB (no longer traded)"]
    redis.hset.assert_not_called()
    assert asyncio.run(left_positions(redis, bot, set(), True)) == []
    redis.hset.assert_called_once()
    assert asyncio.run(left_positions(None, bot, set(), False)) == []


def test_the_grid_stays_off_while_its_account_is_changed(monkeypatch):
    bot, _ = _still_grid()
    monkeypatch.setattr("app.real_grid_bot.get_risk_manager", lambda: MagicMock(state=MagicMock(halted=False)))
    asyncio.run(bot.account_change(orders_closed=True))
    assert bot.enable() is False and asyncio.run(bot.force_restart()) is False
    bot._moving_until = 0.0
    assert bot.enable() is True


def test_the_grid_cannot_be_started_while_the_question_is_answered(monkeypatch):
    bot, _ = _still_grid()
    monkeypatch.setattr("app.real_grid_bot.get_risk_manager", lambda: MagicMock(state=MagicMock(halted=False)))
    started = []

    async def keys(pattern):
        started.append(bot.enable())
        return []

    bot._redis.keys = keys
    assert asyncio.run(bot.account_change(orders_closed=True)) == {"busy": [], "orders": [], "holding": []}
    assert started == [False] and bot._enabled is False


def test_a_refused_question_does_not_lift_the_guard_of_an_approved_one():
    bot, _ = _still_grid()

    async def keys(pattern):
        bot._redis.keys = AsyncMock(return_value=[])
        assert (await bot.account_change(orders_closed=True))["orders"] == []  # asked and approved meanwhile
        bot._last_kill_contained = False
        return []

    bot._redis.keys = keys
    assert asyncio.run(bot.account_change())["orders"]
    assert bot._account_moving()


def test_an_order_sent_just_now_is_not_settled_by_a_look_at_the_exchange():
    bot, _ = _still_grid()
    bot._uncertain_submissions = [{"symbol": "BTCTHB", "side": "BUY", "price": 1.0, "at": time.time()}]
    assert asyncio.run(bot.account_change(orders_closed=True))["orders"] == ["grid BTCTHB: order of unknown outcome"]
    assert not bot._account_moving(), "nothing changes, so the grid may go on"
    bot._uncertain_submissions[0]["at"] -= bot.UNCERTAIN_GRACE_SEC + 1
    assert asyncio.run(bot.account_change(orders_closed=True))["orders"] == []


def test_a_grid_that_has_not_started_does_not_answer_for_its_lots():
    bot, _ = _still_grid()
    bot.states.clear()
    assert asyncio.run(bot.account_change(orders_closed=True))["busy"]


@pytest.mark.parametrize("module, name", [("app.dca_bot", "DCABot"), ("app.trend_bot", "TrendFollowingBot")])
def test_bots_that_are_off_tell_whether_their_saved_coins_were_read(module, name):
    bot = getattr(importlib.import_module(module), name)()
    bot.configs = [MagicMock(symbol="BTCTHB")]
    assert asyncio.run(bot._load_states()) is False
    bot._redis = MagicMock(hgetall=AsyncMock(return_value={}))
    assert asyncio.run(bot._load_states()) is True
    bot._redis.hgetall.side_effect = ConnectionError("down")
    assert asyncio.run(bot._load_states()) is False


def test_the_account_stays_when_the_saved_lots_were_not_read():
    bot, _ = _still_grid()
    bot._redis = None
    assert asyncio.run(bot.account_change(orders_closed=True, coins_sold=True))["busy"]
