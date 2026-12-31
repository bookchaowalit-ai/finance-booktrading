"""Kill switch containment: stop the Go loop, cancel exchange orders, explicit reset."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

import app.real_grid_bot as real_grid_bot
from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState
from app.risk_manager import RiskManager


def _response(status, payload=None):
    return httpx.Response(status, json=payload or {}, request=httpx.Request("GET", "http://backend"))


def _bot(monkeypatch, stop_status=200, open_orders=None, final_executed=None, go_symbol="", go_symbols=None, status_ok=True, go_unresolved=None, go_active=False, exchange="binance_th", traded_exchanges=None):
    """Bot with a fake backend; returns (bot, posted urls).

    ``final_executed`` maps orderId -> executedQty that order-status reports
    after the cancel (default 0 for every listed or tracked order; None =
    lookup fails).
    """
    open_orders = open_orders if open_orders is not None else {
        "BTCTHB": [{"orderId": 11}, {"orderId": 12}],
        "ETHTHB": [{"orderId": 21}],
    }
    if final_executed is None:
        final_executed = {o["orderId"]: 0 for orders in open_orders.values() for o in orders} | {11: 0, 12: 0, 21: 0}
    configs = [RealGridConfig(symbol=s) for s in ("BTCTHB", "ETHTHB")]
    bot = RealGridBot(configs=configs)
    bot.states = {
        "BTCTHB": RealGridState(symbol="BTCTHB", active_buys={2_000_000.0: "11"}, active_sells={2_100_000.0: "12"}),
        "ETHTHB": RealGridState(symbol="ETHTHB", active_buys={80_000.0: "21"}),
    }
    bot._journal = MagicMock(record_exit=AsyncMock())
    bot._save_state = AsyncMock()
    risk = RiskManager()
    bot._risk = risk
    monkeypatch.setattr(real_grid_bot, "get_risk_manager", lambda: risk)
    monkeypatch.setattr(real_grid_bot, "get_real_grid_bot", lambda: bot, raising=False)

    posted = []

    async def post(url, json=None):
        posted.append((url, json))
        if url.endswith("/api/bot/stop"):
            return _response(stop_status)
        return _response(200)

    async def get(url, params=None):
        if url.endswith("/api/bot/status"):
            if not status_ok:
                return _response(502)
            return _response(200, {
                "is_active": go_active, "symbol": go_symbol, "symbols": go_symbols or [],
                "unresolved_orders": go_unresolved or [],
                "exchange": exchange, "traded_exchanges": traded_exchanges or [exchange],
            })
        if url.endswith("/api/trade/order-status"):
            oid = int(params["orderId"])
            executed = final_executed.get(oid)
            if executed is None:
                return _response(502)
            return _response(200, {"status": "CANCELED", "executedQty": str(executed)})
        return _response(200, {"orders": open_orders.get(params["symbol"], [])})

    bot._http = MagicMock(post=AsyncMock(side_effect=post), get=AsyncMock(side_effect=get))
    return bot, posted


@pytest.mark.asyncio
async def test_kill_stops_go_loop_first_then_cancels_every_open_order(monkeypatch):
    bot, posted = _bot(monkeypatch)

    result = await bot.kill()

    urls = [u for u, _ in posted]
    assert urls[0].endswith("/api/bot/stop"), "the Go loop must stop before orders are drained"
    cancelled = sorted(body["orderId"] for u, body in posted if u.endswith("/api/trade/cancel-order"))
    assert cancelled == [11, 12, 21]
    assert result["go_bot_stopped"] is True
    assert result["cancelled"] == 3
    assert result["failed"] == []
    assert bot._enabled is False
    assert bot.states["BTCTHB"].active_buys == {} and bot.states["BTCTHB"].active_sells == {}
    assert bot.states["ETHTHB"].active_buys == {}


@pytest.mark.asyncio
async def test_kill_treats_go_not_running_as_stopped(monkeypatch):
    bot, _ = _bot(monkeypatch, stop_status=409)
    result = await bot.kill()
    assert result["go_bot_stopped"] is True


@pytest.mark.asyncio
async def test_kill_still_cancels_when_go_stop_fails(monkeypatch):
    bot, _ = _bot(monkeypatch, stop_status=500)
    result = await bot.kill()
    assert result["go_bot_stopped"] is False
    assert result["cancelled"] == 3
    assert result["contained"] is False


@pytest.mark.asyncio
async def test_kill_reports_orders_it_could_not_cancel(monkeypatch):
    bot, _ = _bot(monkeypatch)

    async def post(url, json=None):
        if url.endswith("/api/trade/cancel-order") and json["orderId"] == 12:
            return _response(502)
        return _response(200)

    bot._http.post = AsyncMock(side_effect=post)
    result = await bot.kill()
    assert result["failed"] == [{"symbol": "BTCTHB", "orderId": 12}]
    assert result["contained"] is False
    # A failed cancel stays tracked so reconciliation can still see it.
    assert bot.states["BTCTHB"].active_sells == {2_100_000.0: "12"}


@pytest.mark.asyncio
async def test_risk_halt_triggers_containment(monkeypatch):
    bot, _ = _bot(monkeypatch)
    bot.contain = AsyncMock(return_value={})

    bot._risk._halt("Daily loss limit hit")
    await asyncio.sleep(0)

    assert bot._enabled is False
    bot.contain.assert_awaited_once()


def test_enable_refuses_while_risk_manager_halted(monkeypatch):
    bot, _ = _bot(monkeypatch)
    bot._enabled = False
    bot._risk.state.halted = True
    bot._risk.state.halt_reason = "drawdown"

    assert bot.enable() is False
    assert bot._enabled is False
    assert bot._risk.state.halted is True, "enable() must not clear the risk halt"


def test_reset_kill_switch_does_not_restart_trading(monkeypatch):
    bot, _ = _bot(monkeypatch)
    bot._enabled = False
    bot._risk.state.halted = True

    bot._risk.reset_kill_switch()

    assert bot._risk.state.halted is False
    assert bot._enabled is False, "reset must not re-enable the bot; enable is its own step"
    assert bot.enable() is True
    assert bot._enabled is True


@pytest.mark.asyncio
async def test_enable_endpoint_is_409_while_risk_halted(monkeypatch):
    from fastapi import FastAPI

    import infrastructure.api.app as api_module

    bot, _ = _bot(monkeypatch)
    bot._risk.state.halted = True
    monkeypatch.setattr(api_module, "API_TOKEN", "t")
    app = FastAPI()
    app.state.config = {}
    api_module.register_routes(app)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/real-grid/enable", headers={"Authorization": "Bearer t"})
    assert resp.status_code == 409
    assert bot._risk.state.halted is True


@pytest.mark.asyncio
async def test_kill_waits_for_in_flight_order_and_blocks_its_submission(monkeypatch):
    """A kill during a balance check must not let that order reach the exchange."""
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", True)
    bot, posted = _bot(monkeypatch, open_orders={})
    cfg = bot.configs[0]
    state = bot.states[cfg.symbol]
    state.current_order_size = 0.00005
    gate = asyncio.Event()

    async def slow_buy_check(*_args):
        await gate.wait()
        return True

    bot._can_place_buy = slow_buy_check
    bot._account_value_quote = AsyncMock(return_value=1_000_000.0)
    bot._risk.check_order_allowed = MagicMock(return_value=(True, "OK"))

    place = asyncio.create_task(bot._place_grid_order(cfg, state, "BUY", 2_000_000.0))
    await asyncio.sleep(0)
    kill = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.05)
    assert not kill.done(), "containment must wait for the in-flight order"

    gate.set()
    assert await place is False
    result = await kill
    assert not any(u.endswith("/api/trade/order") for u, _ in posted)
    assert result["contained"] is True


@pytest.mark.asyncio
async def test_kill_endpoint_fails_loudly_when_not_contained(monkeypatch):
    from fastapi import FastAPI

    import infrastructure.api.app as api_module

    bot, _ = _bot(monkeypatch, stop_status=500)
    monkeypatch.setattr(api_module, "API_TOKEN", "t")
    app = FastAPI()
    app.state.config = {}
    api_module.register_routes(app)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/real-grid/kill", headers={"Authorization": "Bearer t"})
    assert resp.status_code == 503
    assert resp.json()["contained"] is False
    assert bot._enabled is False


@pytest.mark.asyncio
async def test_enable_refused_while_containment_runs(monkeypatch):
    bot, _ = _bot(monkeypatch)
    gate = asyncio.Event()
    original_get = bot._http.get

    async def slow_get(url, params=None):
        await gate.wait()
        return await original_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=slow_get)
    kill = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.01)

    assert bot.enable() is False
    assert bot._enabled is False
    gate.set()
    await kill
    assert bot.enable() is True


@pytest.mark.asyncio
async def test_partially_filled_buy_becomes_a_protected_lot(monkeypatch):
    bot, _ = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [{"orderId": 11, "side": "BUY", "executedQty": "0.00002"}], "ETHTHB": []},
        final_executed={11: 0.00002},
    )
    state = bot.states["BTCTHB"]

    result = await bot.kill()

    assert 2_000_000.0 in state.filled_buy_prices, "the bought part must stay a position"
    assert 2_000_000.0 in state.buy_fill_prices
    assert result["partial_fills"] == [
        {"symbol": "BTCTHB", "orderId": 11, "side": "BUY", "executedQty": 0.00002}
    ]
    # The order's lifecycle ends as a (partial) fill, not a plain cancel; the
    # backend journal would otherwise keep it OPEN for good.
    exits = [c.args for c in bot._journal.record_exit.await_args_list if c.args[0] == "11"]
    assert exits == [("11", 2_000_000.0, "FILLED_BUY", 0.0)]


@pytest.mark.asyncio
async def test_overlapping_kills_share_one_containment(monkeypatch):
    bot, posted = _bot(monkeypatch)
    gate = asyncio.Event()
    original_get = bot._http.get

    async def slow_get(url, params=None):
        await gate.wait()
        return await original_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=slow_get)
    first = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.01)
    second = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.01)
    assert bot.enable() is False
    gate.set()
    r1, r2 = await first, await second

    assert r1 == r2
    stops = [u for u, _ in posted if u.endswith("/api/bot/stop")]
    assert len(stops) == 1, "one containment for both kill requests"
    assert bot.enable() is True


@pytest.mark.asyncio
async def test_partial_buy_records_final_executed_quantity(monkeypatch):
    # Snapshot says 0.00002; it filled further before the cancel landed.
    bot, _ = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [{"orderId": 11, "side": "BUY", "executedQty": "0.00002"}], "ETHTHB": []},
        final_executed={11: 0.00003},
    )
    result = await bot.kill()
    state = bot.states["BTCTHB"]
    assert state.lot_qty[2_000_000.0] == pytest.approx(0.00003)
    assert result["partial_fills"][0]["executedQty"] == pytest.approx(0.00003)


@pytest.mark.asyncio
async def test_unreconciled_cancel_is_not_contained(monkeypatch):
    bot, _ = _bot(monkeypatch, final_executed={11: 0, 12: None, 21: 0})
    result = await bot.kill()
    assert result["unreconciled"] == [{"symbol": "BTCTHB", "orderId": 12}]
    assert result["contained"] is False


@pytest.mark.asyncio
async def test_go_bot_symbol_is_drained_too(monkeypatch):
    bot, posted = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [], "ETHTHB": [], "BTCUSDT": [{"orderId": 31}]},
        go_symbol="BTCUSDT",
    )
    result = await bot.kill()
    cancelled = [b["orderId"] for u, b in posted if u.endswith("/api/trade/cancel-order")]
    assert cancelled == [31]
    assert result["contained"] is True



@pytest.mark.asyncio
async def test_all_go_traded_symbols_are_drained(monkeypatch):
    bot, posted = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [], "ETHTHB": [], "BTCUSDT": [{"orderId": 31}], "ETHUSDT": [{"orderId": 41}]},
        go_symbols=["BTCUSDT", "ETHUSDT"],
    )
    await bot.kill()
    cancelled = sorted(b["orderId"] for u, b in posted if u.endswith("/api/trade/cancel-order"))
    assert cancelled == [31, 41]


@pytest.mark.asyncio
async def test_go_status_failure_is_not_contained(monkeypatch):
    bot, _ = _bot(monkeypatch, status_ok=False)
    result = await bot.kill()
    assert result["contained"] is False


@pytest.mark.asyncio
async def test_kill_retry_still_drains_go_symbols_from_the_first_attempt(monkeypatch):
    bot, _ = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [], "ETHTHB": [], "BTCUSDT": [{"orderId": 31}]},
        go_symbols=["BTCUSDT"],
    )
    real_post = bot._http.post.side_effect

    async def failing_cancel(url, json=None):
        if url.endswith("/api/trade/cancel-order"):
            return _response(502)
        return await real_post(url, json=json)

    bot._http.post = AsyncMock(side_effect=failing_cancel)
    assert (await bot.kill())["contained"] is False

    # Retry: Go no longer reports the symbol, the cancel now works.
    bot2_posted = []

    async def post(url, json=None):
        bot2_posted.append((url, json))
        return _response(200)

    bot._http.post = AsyncMock(side_effect=post)
    orig_get = bot._http.get.side_effect

    async def get(url, params=None):
        if url.endswith("/api/bot/status"):
            return _response(200, {"is_active": False, "symbols": []})
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)
    result = await bot.kill()
    assert [b["orderId"] for u, b in bot2_posted if u.endswith("/api/trade/cancel-order")] == [31]
    assert result["contained"] is True


@pytest.mark.asyncio
async def test_unresolved_final_execution_keeps_order_tracked(monkeypatch):
    bot, _ = _bot(monkeypatch, final_executed={11: 0, 12: None, 21: 0})
    await bot.kill()
    assert bot.states["BTCTHB"].active_sells == {2_100_000.0: "12"}, "sync must still resolve it"


@pytest.mark.asyncio
async def test_partial_ordinary_sell_shrinks_its_lot(monkeypatch):
    bot, _ = _bot(
        monkeypatch,
        open_orders={"BTCTHB": [{"orderId": 12, "side": "SELL", "executedQty": "0.3"}], "ETHTHB": []},
        final_executed={11: 0, 12: 0.3, 21: 0},  # the tracked BUYs left the book without a fill
    )
    state = bot.states["BTCTHB"]
    state.filled_buy_prices = {2_000_000.0: 0}
    state.buy_fill_prices = {2_000_000.0: 1.0}
    state.lot_qty = {2_000_000.0: 1.0}
    await bot.kill()
    assert state.lot_qty[2_000_000.0] == pytest.approx(0.7)


@pytest.mark.asyncio
async def test_go_symbols_are_read_after_the_stop(monkeypatch):
    """A signal trade during the stop adds a symbol; drain must see it."""
    bot, posted = _bot(monkeypatch, open_orders={"BTCTHB": [], "ETHTHB": [], "SOLUSDT": [{"orderId": 51}]})
    stopped = {"v": False}
    orig_post = bot._http.post.side_effect
    orig_get = bot._http.get.side_effect

    async def post(url, json=None):
        if url.endswith("/api/bot/stop"):
            stopped["v"] = True
        return await orig_post(url, json=json)

    async def get(url, params=None):
        if url.endswith("/api/bot/status"):
            return _response(200, {"symbols": ["SOLUSDT"] if stopped["v"] else []})
        return await orig_get(url, params=params)

    bot._http.post = AsyncMock(side_effect=post)
    bot._http.get = AsyncMock(side_effect=get)
    await bot.kill()
    assert [b["orderId"] for u, b in posted if u.endswith("/api/trade/cancel-order")] == [51]


@pytest.mark.asyncio
async def test_containment_waits_for_the_running_tick(monkeypatch):
    bot, posted = _bot(monkeypatch)
    async with bot._tick_lock:
        kill = asyncio.create_task(bot.kill())
        await asyncio.sleep(0.05)
        assert not any(u.endswith("/api/trade/cancel-order") for u, _ in posted), "drained during a tick"
        assert any(u.endswith("/api/bot/stop") for u, _ in posted), "the Go stop must not wait for the tick"
    await kill
    assert any(u.endswith("/api/trade/cancel-order") for u, _ in posted)


@pytest.mark.asyncio
async def test_unresolved_cancel_is_rechecked_on_retry(monkeypatch):
    final = {11: 0, 12: None, 21: 0}
    bot, _ = _bot(monkeypatch, final_executed=final)
    assert (await bot.kill())["contained"] is False

    # Retry: order 12 is no longer open on the exchange and still unresolved.
    orig_get = bot._http.get.side_effect

    async def get(url, params=None):
        if url.endswith("/api/trade/open-orders"):
            return _response(200, {"orders": []})
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)
    assert (await bot.kill())["contained"] is False, "12 still unresolved"

    final[12] = 0  # exchange now answers
    result = await bot.kill()
    assert result["contained"] is True
    assert bot.states["BTCTHB"].active_sells == {}


@pytest.mark.asyncio
async def test_go_unresolved_submission_is_not_contained(monkeypatch):
    """A Go order whose outcome is unknown may still go live after the drain."""
    bot, _ = _bot(monkeypatch, go_unresolved=[{"symbol": "BTCTHB", "client_order_id": "grid-x-1"}])
    result = await bot.kill()
    assert result["contained"] is False
    assert {"symbol": "BTCTHB", "orderId": None, "reason": "go_unresolved"} in result["failed"]


@pytest.mark.asyncio
async def test_uncertain_python_submission_blocks_containment_until_grace(monkeypatch):
    """An order POST with an unknown outcome may surface after the drain lists
    open orders, so containment waits until a listing taken after the grace
    period would show it."""
    bot, _ = _bot(monkeypatch)
    bot._uncertain_submissions.append({"symbol": "BTCTHB", "side": "BUY", "price": 2_000_000.0, "at": time.time()})

    first = await bot.kill()
    assert first["contained"] is False
    assert [u["symbol"] for u in first["uncertain"]] == ["BTCTHB"]

    bot._uncertain_submissions[0]["at"] -= bot.UNCERTAIN_GRACE_SEC + 1
    retry = await bot.kill()
    assert retry["contained"] is True
    assert retry["uncertain"] == []
    assert bot._uncertain_submissions == []


@pytest.mark.asyncio
async def test_uncertain_submission_stays_when_its_listing_fails(monkeypatch):
    bot, _ = _bot(monkeypatch)
    bot._uncertain_submissions.append({"symbol": "BTCTHB", "side": "BUY", "price": 1.0, "at": time.time() - 3600})
    get = bot._http.get.side_effect

    async def failing_btc(url, params=None):
        if url.endswith("/api/trade/open-orders") and params["symbol"] == "BTCTHB":
            return _response(502)
        return await get(url, params=params)

    bot._http.get.side_effect = failing_btc
    result = await bot.kill()
    assert result["contained"] is False
    assert len(bot._uncertain_submissions) == 1


def _placing_bot(monkeypatch):
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", True)
    cfg = RealGridConfig(symbol="BTCTHB", order_size=0.0001)
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BTCTHB", current_order_size=0.0001)
    bot.states[cfg.symbol] = state
    bot._risk = MagicMock(check_order_allowed=MagicMock(return_value=(True, "")))
    bot._can_place_sell = AsyncMock(return_value=True)
    bot._journal = MagicMock(record_entry=AsyncMock())
    bot._http = MagicMock()
    return bot, cfg, state


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["timeout", 502, 504])
async def test_order_post_with_unknown_outcome_is_recorded_uncertain(monkeypatch, outcome):
    bot, cfg, state = _placing_bot(monkeypatch)
    if outcome == "timeout":
        bot._http.post = AsyncMock(side_effect=httpx.ReadTimeout("slow"))
    else:
        bot._http.post = AsyncMock(return_value=_response(outcome, {"error": "order state unknown"}))

    placed = await bot._place_grid_order(cfg, state, "SELL", 2_100_000.0)

    assert placed is False
    assert [(u["symbol"], u["side"]) for u in bot._uncertain_submissions] == [("BTCTHB", "SELL")]
    assert bot._inflight_orders == 0


@pytest.mark.asyncio
async def test_rejected_order_is_not_uncertain(monkeypatch):
    bot, cfg, state = _placing_bot(monkeypatch)
    bot._http.post = AsyncMock(return_value=_response(400, {"error": "insufficient balance"}))
    await bot._place_grid_order(cfg, state, "SELL", 2_100_000.0)
    assert bot._uncertain_submissions == []


@pytest.mark.asyncio
async def test_go_bot_restarted_before_drain_is_not_contained(monkeypatch):
    """A Start that lands between the stop and the status read means the Go
    loop may be placing orders again."""
    bot, _ = _bot(monkeypatch, go_active=True)
    result = await bot.kill()
    assert result["contained"] is False
    assert {"symbol": None, "orderId": None, "reason": "go_running"} in result["failed"]


@pytest.mark.asyncio
async def test_symbols_traded_on_another_exchange_are_not_contained(monkeypatch):
    """The drain lists and cancels on the current exchange only."""
    bot, _ = _bot(monkeypatch, exchange="binance_th", traded_exchanges=["binance", "binance_th"])
    result = await bot.kill()
    assert result["contained"] is False
    assert {"symbol": None, "orderId": None, "reason": "other_exchange", "exchange": "binance"} in result["failed"]


@pytest.mark.asyncio
async def test_unknown_exchange_is_not_contained(monkeypatch):
    """A symbol with no recorded exchange is not known to be drained."""
    bot, _ = _bot(monkeypatch, exchange="", traded_exchanges=["unknown"])
    result = await bot.kill()
    assert result["contained"] is False
    assert any(f.get("reason") == "other_exchange" for f in result["failed"])


@pytest.mark.asyncio
async def test_kill_never_books_a_go_order_against_python_lots(monkeypatch):
    # 12 is tracked here too: an earlier version may have adopted it.
    orders = {
        "BTCTHB": [
            {"orderId": 11, "side": "BUY", "price": "2000000", "clientOrderId": "grid-ab12-1-k1"},
            {"orderId": 12, "side": "SELL", "price": "2100000", "clientOrderId": "sig-ab12-2-k1"},
        ],
    }
    bot, _ = _bot(monkeypatch, open_orders=orders, final_executed={11: 0.5, 12: 0.5, 21: 0})
    bot._book_kill_cancel = AsyncMock()

    result = await bot.kill()

    booked = [call.args[2] for call in bot._book_kill_cancel.await_args_list]
    assert "11" not in booked and "12" not in booked
    state = bot.states["BTCTHB"]
    assert not state.active_buys and not state.active_sells
    assert not [key for key in bot._unresolved_cancels if key[0] == "BTCTHB"]
    assert result["cancelled"] >= 2
    assert {(f["orderId"], f["executedQty"]) for f in result["partial_fills"]} == {(11, 0.5), (12, 0.5)}


@pytest.mark.asyncio
async def test_kill_reports_a_go_fill_only_when_the_order_has_ended():
    """A status read right after the cancel can be stale: the fill is asked for
    again by the next containment."""
    bot = RealGridBot()
    bot._go_cancels[("BTCTHB", "11")] = "BUY"
    answers = [{"status": "NEW", "executedQty": "0"}, {"status": "CANCELED", "executedQty": "0.5"}]

    async def status(client, symbol, order_id):
        return answers.pop(0)

    bot._order_status = status
    first = {"unreconciled": [], "partial_fills": []}
    await bot._report_go_fill(None, first, "BTCTHB", "11", "BUY")
    assert first["unreconciled"] and not first["partial_fills"]
    second = {"unreconciled": [], "partial_fills": []}
    await bot._report_go_fill(None, second, "BTCTHB", "11", "BUY")
    assert second["partial_fills"][0]["executedQty"] == 0.5 and not bot._go_cancels


@pytest.mark.asyncio
async def test_unreported_go_cancels_survive_a_restart():
    class Store:
        saved = None

        async def set(self, key, value):
            self.saved = (key, value)

        async def get(self, key):
            return self.saved[1] if self.saved and self.saved[0] == key else None

    store = Store()
    bot = RealGridBot()
    bot.set_redis(store)
    bot._go_cancels[("BTCTHB", "11")] = "BUY"
    await bot._save_go_cancels()
    restarted = RealGridBot()
    restarted.set_redis(store)
    await restarted._load_go_cancels()
    assert restarted._go_cancels == {("BTCTHB", "11"): "BUY"}


def _with_main_account(bot, main):
    """The main bot has an account of its own; main(symbol) answers its order list."""
    orig_get = bot._http.get.side_effect

    async def get(url, params=None):
        if url.endswith("/api/trade/open-orders") and params.get("account") == "main":
            return main(params["symbol"])
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)


@pytest.mark.asyncio
async def test_kill_cancels_on_the_main_bots_own_account_without_booking_it(monkeypatch):
    bot, posted = _bot(monkeypatch)
    order = {"orderId": 77, "side": "SELL", "price": "2100000", "status": "NEW", "origQty": "1"}
    _with_main_account(bot, lambda symbol: _response(200, {"own_account": True, "orders": [order] if symbol == "BTCTHB" else []}))
    booked = []
    orig = bot._book_kill_cancel

    async def book(result, symbol, order_id, *rest, **kwargs):
        booked.append(order_id)
        return await orig(result, symbol, order_id, *rest, **kwargs)

    bot._book_kill_cancel = book
    await bot.kill()
    cancels = {b["orderId"]: b.get("account") for u, b in posted if u.endswith("/api/trade/cancel-order")}
    assert cancels.pop(77) == "main"
    assert cancels and set(cancels.values()) == {None}, "the grid's own are cancelled on its account"
    assert "77" not in booked


@pytest.mark.asyncio
async def test_an_unread_main_account_does_not_stop_the_other_cancels(monkeypatch):
    bot, posted = _bot(monkeypatch)
    _with_main_account(bot, lambda symbol: _response(502))
    result = await bot.kill()
    assert [b for u, b in posted if u.endswith("/api/trade/cancel-order")], "nothing cancelled"
    assert result["contained"] is False
    assert any(f.get("reason") == "main_account" for f in result["failed"])


@pytest.mark.asyncio
async def test_main_orders_listed_with_unsure_keys_are_cancelled_but_not_contained(monkeypatch):
    bot, posted = _bot(monkeypatch)
    order = {"orderId": 77, "side": "SELL", "price": "2100000", "status": "NEW", "origQty": "1"}
    _with_main_account(bot, lambda symbol: _response(200, {"own_account": True, "keys_unread": True, "orders": [order] if symbol == "BTCTHB" else []}))
    result = await bot.kill()
    assert 77 in [b["orderId"] for u, b in posted if u.endswith("/api/trade/cancel-order")]
    assert result["contained"] is False
    assert any(f.get("reason") == "main_account" for f in result["failed"])


@pytest.mark.asyncio
async def test_kill_cancels_on_the_main_account_what_was_listed_while_it_was_shared(monkeypatch):
    bot, _ = _bot(monkeypatch)
    tried = []

    async def cancel(symbol, order_id, *args, account=None, **kwargs):
        tried.append((order_id, account))
        return account == "main"

    bot._cancel_order = cancel
    await bot.kill()
    ids = {order_id for order_id, account in tried if account is None}
    assert ids and ids <= {order_id for order_id, account in tried if account == "main"}


@pytest.mark.asyncio
async def test_an_account_split_during_the_kill_is_not_contained(monkeypatch):
    bot, _ = _bot(monkeypatch)
    _with_main_account(bot, lambda symbol: _response(200, {"own_account": False, "orders": []}))
    orig_get = bot._http.get.side_effect

    async def get(url, params=None):
        if url.endswith("/api/trade/open-orders") and params.get("account") != "main":
            return _response(200, {"own_account": True, "account": "binance_th:new", "orders": []})
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)
    result = await bot.kill()
    assert result["contained"] is False
    assert any(f.get("reason") == "account_changed" for f in result["failed"])


def _other_bot(monkeypatch, bot):
    """A DCA bot that runs, with a fake backend of its own."""
    from app.dca_bot import DCABot

    dca = DCABot()
    dca._running = True
    dca._http = MagicMock(post=AsyncMock(return_value=_response(201)))
    monkeypatch.setattr(type(bot), "_other_bots", staticmethod(lambda: [("dca", dca)]))
    return dca


ORDER = {"symbol": "BTCTHB", "side": "BUY", "quantity": 1, "price": 1}


@pytest.mark.asyncio
async def test_kill_halts_the_other_bots_before_the_drain(monkeypatch):
    bot, posted = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    result = await bot.kill()
    assert result["contained"] is True
    assert dca._running is False
    with pytest.raises(RuntimeError):
        await dca._send_order("http://backend/api/trade/order", ORDER)
    dca._http.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_kill_waits_for_an_order_the_other_bot_is_sending(monkeypatch):
    bot, posted = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    release = asyncio.Event()

    async def slow(url, json=None):
        await release.wait()
        return _response(201)

    dca._http.post = slow
    sending = asyncio.create_task(dca._send_order("http://backend/api/trade/order", ORDER))
    await asyncio.sleep(0)
    kill = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.05)
    assert not [u for u, _ in posted if u.endswith("/api/trade/cancel-order")], "listed before the order was in"
    release.set()
    await sending
    assert (await kill)["contained"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [httpx.ReadTimeout("late"), _response(502)])
async def test_an_order_of_the_other_bot_without_an_answer_is_not_contained(monkeypatch, answer):
    bot, _ = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    dca._http.post = AsyncMock(side_effect=[answer])
    try:
        await dca._send_order("http://backend/api/trade/order", ORDER)
    except httpx.ReadTimeout:
        pass
    result = await bot.kill()
    assert result["contained"] is False
    assert any(f.get("reason") == "dca_uncertain" for f in result["failed"])
    dca._unsure_orders[0]["at"] -= bot.UNCERTAIN_GRACE_SEC
    assert (await bot.kill())["contained"] is True, "by now the drain would have listed it"


@pytest.mark.asyncio
async def test_other_bot_started_again_during_the_kill(monkeypatch):
    bot, _ = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    dca.halt = lambda: None
    result = await bot.kill()
    assert result["contained"] is False
    assert any(f.get("reason") == "dca_running" for f in result["failed"])


@pytest.mark.asyncio
@pytest.mark.parametrize("second", [
    _response(200, {"orders": [], "account": "binance_th:new"}),
    _response(502),
])
async def test_main_keys_changed_or_unread_during_the_kill_are_not_contained(monkeypatch, second):
    """The drain itself saw one account only: the change came right before or after it."""
    bot, _ = _bot(monkeypatch)
    orig_get = bot._http.get.side_effect
    asked = []

    async def get(url, params=None):
        if url.endswith("/api/trade/open-orders") and "account" not in params and "exchange" not in params:
            asked.append(params)
            if len(asked) == 2:
                return second
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)
    result = await bot.kill()
    assert len(asked) == 2
    assert result["contained"] is False
    assert any(f.get("reason") in ("account_changed", "account_unread") for f in result["failed"])


@pytest.mark.asyncio
async def test_symbols_are_read_after_the_other_bots_orders_are_in(monkeypatch):
    bot, posted = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    seen = []
    orig_get = bot._http.get.side_effect

    async def get(url, params=None):
        if url.endswith("/api/bot/status"):
            seen.append(dca._sending)
        return await orig_get(url, params=params)

    bot._http.get = AsyncMock(side_effect=get)
    release = asyncio.Event()

    async def slow(url, json=None):
        await release.wait()
        return _response(201)

    dca._http.post = slow
    sending = asyncio.create_task(dca._send_order("http://backend/api/trade/order", ORDER))
    await asyncio.sleep(0)
    kill = asyncio.create_task(bot.kill())
    await asyncio.sleep(0.05)
    release.set()
    await sending
    await kill
    assert seen and not any(seen)


@pytest.mark.asyncio
async def test_kill_goes_on_without_a_bot_that_cannot_be_made(monkeypatch):
    def broken():
        raise ValueError("bad DCA_INTERVAL_SEC")

    monkeypatch.setattr("app.dca_bot.get_dca_bot", broken)
    bot, posted = _bot(monkeypatch)
    result = await bot.kill()
    assert result["go_bot_stopped"] is True
    assert result["contained"] is True
    assert bot._containing == 0


@pytest.mark.asyncio
async def test_unsure_order_is_known_for_the_change_of_keys(monkeypatch):
    bot, _ = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    dca._http.post = AsyncMock(return_value=_response(502))
    await dca._send_order("http://backend/api/trade/order", ORDER)
    dca.halt()
    assert [o["symbol"] for o in dca.unsure_orders(bot.UNCERTAIN_GRACE_SEC)] == ["BTCTHB"]
    assert dca.unsure_orders(0) == []


@pytest.mark.asyncio
async def test_a_bot_is_mid_trade_until_its_loop_saved_the_order(monkeypatch):
    bot, _ = _bot(monkeypatch)
    dca = _other_bot(monkeypatch, bot)
    dca.halt()
    assert dca.mid_trade is False
    dca._running = True
    await dca._send_order("http://backend/api/trade/order", ORDER)
    dca.halt()
    assert dca.mid_trade is True
    dca._save_state = AsyncMock(return_value=False)
    await dca.save_unsaved()
    assert dca.mid_trade is True
    dca._save_state = AsyncMock(return_value=True)
    await dca.save_unsaved()
    assert dca.mid_trade is False
