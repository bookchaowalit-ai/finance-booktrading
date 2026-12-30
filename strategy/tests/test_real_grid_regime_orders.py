"""RealGrid order handling across regime switches (registry CR-01-10).

Spec:
- BUYs never exceed grid_levels: a BUY still open at another price counts.
- On a regime switch (not into extreme, which pauses the grid), open BUYs are
  cancelled through the confirmed-cancel path so the grid is re-placed at
  the new spacing; an unconfirmed cancel stays tracked; SELLs (exits of
  held lots) are left alone.
- high_vol widens the ATR-derived spacing 1.5x, capped at max_spacing_pct;
  the fixed-spacing fallback is not widened twice.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

import app.real_grid_bot as real_grid_bot
from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState


@pytest.fixture(autouse=True)
def _mainnet(monkeypatch):
    """Order-handling tests exercise the mainnet path (the guard is tested
    separately); nothing reaches an exchange, every call is mocked."""
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", True)


def _cfg_for(symbol, **over):
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    kw = {k: v for k, v in defaults.items() if hasattr(RealGridConfig, k)}
    kw.update(over)
    return RealGridConfig(symbol=symbol, **kw)


def _bot(cfg, owned=("b1", "b2", "old-buy")):
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol=cfg.symbol)
    bot.states[cfg.symbol] = state
    bot._place_grid_order = AsyncMock()
    bot._owned(cfg.symbol).update(owned)  # orders RealGrid placed itself
    bot._last_sync_ok[cfg.symbol] = 0.0  # one (old) successful sync: BUYs allowed
    return bot, state


@pytest.mark.asyncio
async def test_open_buy_at_another_price_counts_toward_grid_levels():
    cfg = _cfg_for("BNBTHB", buy_only=True)  # grid_levels 1
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "old-buy"}  # placed at the old spacing
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_buy_is_placed_when_under_grid_levels():
    cfg = _cfg_for("BNBTHB", buy_only=True)
    bot, state = _bot(cfg)
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_awaited_once()
    assert bot._place_grid_order.await_args.args[2] == "BUY"


@pytest.mark.asyncio
async def test_sells_are_still_placed_when_buys_are_capped():
    cfg = _cfg_for("BNBTHB", buy_only=False)
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "old-buy"}
    bot._add_to_lot(state, 9_500.0, cfg.order_size)  # a lot the grid bought
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    sides = [c.args[2] for c in bot._place_grid_order.await_args_list]
    assert "BUY" not in sides
    assert "SELL" in sides


@pytest.mark.asyncio
@pytest.mark.parametrize("prev,new", [("normal", "high_vol"), ("high_vol", "normal"), ("low_vol", "high_vol")])
async def test_regime_switch_cancels_open_buys_only(prev, new):
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    state.active_sells = {10_400.0: "s1"}
    state.order_times = {"b1": 1.0, "s1": 1.0}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    bot._journal = MagicMock()
    bot._journal.record_exit = AsyncMock()
    await bot._reprice_on_regime_switch(cfg, state, prev, new)
    bot._cancel_order.assert_awaited_once_with(cfg.symbol, "b1", close_journal=False)
    assert state.active_buys == {}
    assert state.active_sells == {10_400.0: "s1"}
    assert "b1" not in state.order_times


@pytest.mark.asyncio
async def test_unconfirmed_cancel_keeps_the_buy_tracked():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=False)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    assert state.active_buys == {9_800.0: "b1"}


@pytest.mark.asyncio
@pytest.mark.parametrize("prev,new", [("normal", "normal"), ("high_vol", "high_vol"), ("normal", "extreme")])
async def test_no_reprice_without_a_spacing_switch(prev, new):
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._reprice_on_regime_switch(cfg, state, prev, new)
    bot._cancel_order.assert_not_awaited()


def _klines_with_atr_pct(pct, price=100_000.0, n=15):
    half = price * pct / 100.0 / 2.0
    return [[i * 3_600_000, str(price), str(price + half), str(price - half), str(price), "1"] for i in range(n)]


@pytest.mark.asyncio
async def test_high_vol_widens_atr_spacing_up_to_the_ceiling():
    cfg = _cfg_for("ETHTHB")  # ATR pair, max_spacing_pct 5.0
    bot, _ = _bot(cfg)
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = _klines_with_atr_pct(2.0)
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    normal = await bot._calculate_atr_spacing(cfg, 100_000.0)
    widened = await bot._calculate_atr_spacing(cfg, 100_000.0, multiplier=1.5)
    assert widened == pytest.approx(min(cfg.max_spacing_pct, normal * 1.5))
    assert widened > normal
    cfg.max_spacing_pct = normal * 1.2
    capped = await bot._calculate_atr_spacing(cfg, 100_000.0, multiplier=1.5)
    assert capped == pytest.approx(normal * 1.2)


@pytest.mark.asyncio
async def test_atr_fallback_is_not_widened_twice():
    cfg = _cfg_for("ETHTHB")
    bot, state = _bot(cfg)
    bot._apply_regime_adjustment(cfg, state, "high_vol")  # grid_spacing_pct already 1.5x
    resp = MagicMock()
    resp.status_code = 500
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    assert await bot._calculate_atr_spacing(cfg, 100_000.0, multiplier=1.5) == pytest.approx(cfg.grid_spacing_pct)


# ── review round 6 ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["regrid", "stale"])
async def test_cancelled_buy_partial_fill_is_booked_as_a_lot(path):
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    state.order_times = {"b1": 0.0}  # old enough to be time-stale
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.004)
    bot._book_buy_fill = MagicMock()
    bot._journal = MagicMock()
    bot._journal.record_exit = AsyncMock()
    if path == "regrid":
        await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    else:
        await bot._cancel_stale_orders(cfg, state, 10_000.0)
    bot._book_buy_fill.assert_called_once_with(state, 9_000.0, "b1", 0.004)
    assert state.active_buys == {}


@pytest.mark.asyncio
async def test_cancelled_buy_with_unknown_fill_stays_tracked():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=None)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    assert state.active_buys == {9_800.0: "b1"}


@pytest.mark.asyncio
async def test_failed_regrid_cancel_is_retried_next_tick():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=False)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    assert state.active_buys == {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    bot._journal = MagicMock()
    bot._journal.record_exit = AsyncMock()
    await bot._reprice_on_regime_switch(cfg, state, "high_vol", "high_vol")  # next tick, same regime
    assert state.active_buys == {}


@pytest.mark.asyncio
async def test_regime_detection_failure_keeps_the_previous_regime():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.regime = "high_vol"
    resp = MagicMock()
    resp.status_code = 500
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    assert await bot._detect_regime(cfg, state) == "high_vol"


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", sorted(real_grid_bot.SYMBOL_DEFAULTS))
@pytest.mark.parametrize("regime", ["normal", "low_vol", "high_vol"])
async def test_every_fresh_grid_level_survives_the_next_tick(symbol, regime):
    cfg = _cfg_for(symbol, buy_only=True, max_open_orders=10)
    bot, state = _bot(cfg)
    bot._apply_regime_adjustment(cfg, state, regime)
    price = 1_000_000.0
    spacing_pct = bot._apply_fee_floor(cfg, cfg.grid_spacing_pct)

    async def accept(cfg_, state_, side, p):
        book = state_.active_buys if side == "BUY" else state_.active_sells
        book[p] = f"{side}-{p}"
        state_.order_times[f"{side}-{p}"] = real_grid_bot.time.time()
        bot._owned(cfg_.symbol).add(f"{side}-{p}")
        return True

    bot._place_grid_order = AsyncMock(side_effect=accept)
    await bot._place_grid_levels(cfg, state, price, price * spacing_pct / 100.0)
    assert len(state.active_buys) == cfg.grid_levels
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._cancel_stale_orders(cfg, state, price)
    bot._cancel_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_spacing_shrinking_later_does_not_cancel_a_deep_open_order():
    """SOLTHB placed 2 levels on the 3% fallback; ATR later gives 1%."""
    cfg = _cfg_for("SOLTHB", buy_only=True, grid_levels=2, max_open_orders=10)
    bot, state = _bot(cfg)

    async def accept(cfg_, state_, side, p):
        state_.active_buys[p] = f"b-{p}"
        state_.order_times[f"b-{p}"] = real_grid_bot.time.time()
        return True

    bot._place_grid_order = AsyncMock(side_effect=accept)
    await bot._place_grid_levels(cfg, state, 1_000_000.0, 30_000.0)  # 3% and 6%
    cfg.stale_threshold_pct = 3.5
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._cancel_stale_orders(cfg, state, 1_000_000.0)
    bot._cancel_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_regrid_cancels_in_safety_mode(monkeypatch):
    monkeypatch.setattr(real_grid_bot, "BINANCE_TH_MAINNET", False)
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    bot._cancel_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_fill_after_cancel_is_recorded_unresolved_not_assumed():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=None)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    assert bot._unresolved_cancels[(cfg.symbol, "b1")] == ("BUY", 9_800.0, None)


@pytest.mark.asyncio
async def test_pending_regrid_and_extents_survive_a_restart():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    store = {}
    redis = MagicMock()
    redis.set = AsyncMock(side_effect=lambda k, v: store.__setitem__(k, v))
    redis.get = AsyncMock(side_effect=lambda k: store.get(k))
    bot._redis = redis
    bot._pending_regrid[cfg.symbol] = {"b1"}
    bot._order_extents(cfg.symbol)["b1"] = 2.0
    bot._owned(cfg.symbol).add("b1")
    bot._uncertain(cfg.symbol).add("b1")
    state.active_buys = {9_800.0: "b1"}
    state.regime = "high_vol"
    await bot._save_state(cfg.symbol)
    fresh, _ = _bot(cfg)
    fresh._redis = redis
    assert await fresh._load_state(cfg.symbol)
    assert fresh._pending_regrid[cfg.symbol] == {"b1"}
    assert fresh._order_extents(cfg.symbol) == {"b1": 2.0}
    assert fresh._owned(cfg.symbol) == {"b1"}
    assert fresh._uncertain(cfg.symbol) == {"b1"}
    assert fresh.states[cfg.symbol].regime == "high_vol"


def test_stale_base_comes_from_the_constructed_config():
    cfg = _cfg_for("BNBTHB", stale_threshold_pct=1.2)
    bot, state = _bot(cfg)
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.stale_threshold_pct == pytest.approx(1.2)


def test_grid_levels_must_be_a_whole_number():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    assert bot.update_config("BNBTHB", grid_levels=2.0)
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.grid_levels == 2 and isinstance(cfg.grid_levels, int)
    for bad in (2.5, "2.0", 0, True, None):
        with pytest.raises(ValueError):
            bot.update_config("BNBTHB", grid_levels=bad, grid_spacing_pct=9.9)
    assert cfg.grid_levels == 2
    assert cfg.grid_spacing_pct != 9.9  # a rejected call changes nothing


@pytest.mark.asyncio
@pytest.mark.parametrize("price", [0.0, -5.0, float("nan"), float("inf")])
async def test_non_positive_limit_price_is_never_sent(price):
    cfg = _cfg_for("BNBTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BNBTHB")
    bot._http = MagicMock()
    bot._http.post = AsyncMock()
    assert await bot._place_grid_order(cfg, state, "BUY", price) is False
    bot._http.post.assert_not_awaited()


# ── reconciliation (owner: keep fixing here, 2026-11-29) ────────────────────


def _journal(bot):
    bot._journal = MagicMock()
    bot._journal.record_exit = AsyncMock()


@pytest.mark.asyncio
async def test_regrid_leaves_buys_it_did_not_place():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg, owned=("b1",))
    state.active_buys = {9_800.0: "b1", 9_700.0: "manual"}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    bot._cancel_order.assert_awaited_once_with(cfg.symbol, "b1", close_journal=False)
    assert state.active_buys == {9_700.0: "manual"}


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["regrid", "stale", "bear"])
async def test_unconfirmed_cancel_is_never_assumed_filled_by_sync(path):
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    state.order_times = {"b1": 0.0}
    bot._cancel_order = AsyncMock(return_value=False)  # timed out: outcome unknown
    if path == "regrid":
        await bot._reprice_on_regime_switch(cfg, state, "normal", "high_vol")
    elif path == "stale":
        await bot._cancel_stale_orders(cfg, state, 10_000.0)
    else:
        bot._detect_trend = AsyncMock(return_value="bearish")
        await bot._handle_bear_market(cfg, state, 10_000.0)
    assert state.active_buys == {9_000.0: "b1"}  # still tracked
    assert "b1" in bot._uncertain(cfg.symbol)
    # Next sync: the order is gone and its status cannot be read.
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"orders": []}
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    bot._verify_fill = AsyncMock(return_value="unknown")
    bot._book_buy_fill = MagicMock()
    await bot._sync_open_orders_pass(cfg, state, set())
    bot._book_buy_fill.assert_not_called()
    assert state.active_buys == {9_000.0: "b1"}


@pytest.mark.asyncio
async def test_uncertain_cancel_is_kept_while_the_order_is_still_open():
    """Seeing the BUY open after a timed-out cancel does not prove the cancel
    failed: it may still land, so the mark stays until a final outcome."""
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    bot._uncertain(cfg.symbol).add("b1")
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"orders": [{"orderId": "b1", "status": "NEW", "price": "9000", "side": "BUY"}]}
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    await bot._sync_open_orders_pass(cfg, state, set())
    assert "b1" in bot._uncertain(cfg.symbol)


@pytest.mark.asyncio
async def test_cancel_intent_is_saved_before_the_request():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    seen = {}

    async def save(symbol):
        seen["marked_at_save"] = "b1" in bot._uncertain(symbol)
        return True

    async def cancel(symbol, oid, close_journal=False):
        seen["saved_before_cancel"] = seen.get("marked_at_save", False)
        return True

    bot._redis = MagicMock()  # Redis configured: the intent must be saved first
    bot._save_state = AsyncMock(side_effect=save)
    bot._cancel_order = AsyncMock(side_effect=cancel)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._cancel_and_book_buy(cfg, state, 9_000.0, "b1")
    assert seen["saved_before_cancel"] is True
    assert "b1" not in bot._uncertain(cfg.symbol)  # final outcome known: cleared


@pytest.mark.asyncio
async def test_expired_in_match_is_a_final_cancelled_status():
    cfg = _cfg_for("BNBTHB")
    bot, _ = _bot(cfg)
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"status": "EXPIRED_IN_MATCH"}
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    assert await bot._verify_fill(cfg.symbol, "b1") == "cancelled"


@pytest.mark.asyncio
async def test_bear_market_books_partial_fills():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    bot._detect_trend = AsyncMock(return_value="bearish")
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.003)
    bot._book_buy_fill = MagicMock()
    _journal(bot)
    assert await bot._handle_bear_market(cfg, state, 10_000.0) is True
    bot._book_buy_fill.assert_called_once_with(state, 9_000.0, "b1", 0.003)
    assert state.active_buys == {}


@pytest.mark.asyncio
async def test_order_distance_is_keyed_by_order_id():
    """A new order imported at an old order's price must not inherit its distance."""
    cfg = _cfg_for("BNBTHB", stale_threshold_pct=2.5)
    bot, state = _bot(cfg)
    bot._order_extents(cfg.symbol)["old"] = 10.0  # old deep order, now gone
    state.active_buys = {9_000.0: "new"}  # 10% below 10,000
    state.order_times = {"new": real_grid_bot.time.time()}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._cancel_stale_orders(cfg, state, 10_000.0)
    bot._cancel_order.assert_awaited_once()


@pytest.mark.asyncio
async def test_order_meta_is_pruned_to_tracked_orders():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    bot._order_extents(cfg.symbol).update({"gone": 3.0, "b1": 2.0})
    bot._uncertain(cfg.symbol).update({"gone", "b1"})
    state.active_buys = {9_800.0: "b1"}
    bot._prune_order_meta(cfg.symbol, state)
    assert bot._order_extents(cfg.symbol) == {"b1": 2.0}
    assert bot._uncertain(cfg.symbol) == {"b1"}
    assert "gone" not in bot._owned(cfg.symbol)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("grid_spacing_pct", None),
        ("min_spacing_pct", "1.0"),
        ("stale_threshold_pct", 0),
        ("max_spacing_pct", float("nan")),
    ],
)
def test_spacing_fields_are_validated_before_anything_is_written(field, bad):
    cfg = _cfg_for("BNBTHB")
    bot, _ = _bot(cfg)
    before = cfg.grid_levels
    with pytest.raises(ValueError):
        bot.update_config("BNBTHB", grid_levels=before + 1, **{field: bad})
    assert cfg.grid_levels == before


def test_grid_levels_has_an_upper_limit():
    cfg = _cfg_for("BNBTHB")
    bot, _ = _bot(cfg)
    with pytest.raises(ValueError):
        bot.update_config("BNBTHB", grid_levels=real_grid_bot.MAX_GRID_LEVELS + 1)
    assert bot.update_config("BNBTHB", grid_levels=real_grid_bot.MAX_GRID_LEVELS)


@pytest.mark.asyncio
async def test_lowering_grid_levels_uses_the_regime_adjusted_count():
    cfg = _cfg_for("BNBTHB", grid_levels=3)
    bot, state = _bot(cfg, owned=("b1", "b2"))
    bot._apply_regime_adjustment(cfg, state, "high_vol")  # 3 -> 2 levels
    state.active_buys = {9_800.0: "b1", 9_600.0: "b2"}
    assert bot.update_config("BNBTHB", grid_levels=2)  # high_vol -> 1 level
    assert bot._pending_regrid["BNBTHB"] == {"b1", "b2"}


def test_spacing_floor_above_the_ceiling_is_rejected():
    cfg = _cfg_for("ETHTHB")
    bot, _ = _bot(cfg)
    with pytest.raises(ValueError):
        bot.update_config("ETHTHB", min_spacing_pct=1.0, max_spacing_pct=0.75)


def test_high_vol_floor_never_exceeds_the_ceiling_above_the_fee_floor():
    cfg = _cfg_for("ETHTHB")
    bot, state = _bot(cfg)
    bot.update_config("ETHTHB", min_spacing_pct=0.6, max_spacing_pct=0.75)
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.min_spacing_pct <= 0.75 + 1e-12


@pytest.mark.asyncio
async def test_lowering_grid_levels_regrids_the_extra_buys():
    cfg = _cfg_for("BNBTHB", grid_levels=3)
    bot, state = _bot(cfg, owned=("b1", "b2", "b3"))
    state.active_buys = {9_800.0: "b1", 9_600.0: "b2", 9_400.0: "b3"}
    assert bot.update_config("BNBTHB", grid_levels=1)
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "normal")
    assert len(state.active_buys) <= 1


# ── review round 11 ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_cancel_is_not_sent_when_the_intent_could_not_be_saved():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    bot._redis = MagicMock()
    bot._redis.set = AsyncMock(side_effect=ConnectionError("redis down"))
    bot._cancel_order = AsyncMock(return_value=True)
    assert await bot._cancel_and_book_buy(cfg, state, 9_000.0, "b1") is False
    bot._cancel_order.assert_not_awaited()
    assert state.active_buys == {9_000.0: "b1"}


@pytest.mark.asyncio
async def test_recent_uncertain_buy_submission_holds_a_grid_slot():
    cfg = _cfg_for("BNBTHB", buy_only=True)  # grid_levels 1
    bot, state = _bot(cfg)
    bot._uncertain_submissions.append(
        {"symbol": "BNBTHB", "side": "BUY", "price": 9_700.0, "at": real_grid_bot.time.time()}
    )
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_uncertain_submission_no_longer_holds_a_slot_after_a_sync():
    cfg = _cfg_for("BNBTHB", buy_only=True)
    bot, state = _bot(cfg)
    bot._uncertain_submissions.append(
        {"symbol": "BNBTHB", "side": "BUY", "price": 9_700.0, "at": real_grid_bot.time.time() - 3600}
    )
    bot._last_sync_ok["BNBTHB"] = real_grid_bot.time.time()  # a sync listed no such order
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_awaited_once()


@pytest.mark.asyncio
async def test_buy_cap_is_rechecked_every_tick():
    cfg = _cfg_for("BNBTHB", grid_levels=1)
    bot, state = _bot(cfg, owned=("b1", "b2"))
    state.active_buys = {9_800.0: "b1", 9_600.0: "b2"}  # a late second BUY landed
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "normal")
    assert len(state.active_buys) <= 1


def test_get_config_returns_the_editable_base_values():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    base_spacing = cfg.grid_spacing_pct
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    got = bot.get_config("BNBTHB")
    assert got["grid_spacing_pct"] == pytest.approx(base_spacing)
    assert got["effective"]["grid_spacing_pct"] == pytest.approx(base_spacing * 1.5)
    # Writing back what GET returned must not compound the high_vol widening.
    bot.update_config("BNBTHB", grid_spacing_pct=got["grid_spacing_pct"])
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.grid_spacing_pct == pytest.approx(base_spacing * 1.5)


@pytest.mark.parametrize("base", [1, 4, 5, 8, 10])
def test_low_vol_never_drops_below_the_base_level_count(base):
    assert real_grid_bot._regime_levels(base, "low_vol") >= base
    assert real_grid_bot._regime_levels(base, "low_vol") <= real_grid_bot.MAX_GRID_LEVELS


# ── review round 12 ────────────────────────────────────────────────────────


def _sync_resp(orders, status=200):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = {"orders": orders}
    return resp


@pytest.mark.asyncio
async def test_uncertain_buy_holds_its_slot_until_a_successful_sync_after_grace():
    cfg = _cfg_for("BNBTHB", buy_only=True)  # grid_levels 1
    bot, state = _bot(cfg)
    bot._uncertain_submissions.append(
        {"symbol": "BNBTHB", "side": "BUY", "price": 9_700.0, "at": real_grid_bot.time.time() - 3600}
    )
    # No successful sync since: the slot stays held even past the grace period.
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_not_awaited()
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=_sync_resp([]))
    await bot._sync_open_orders_pass(cfg, state, set())
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_awaited_once()


@pytest.mark.asyncio
async def test_save_failure_keeps_an_earlier_uncertain_mark():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    bot._uncertain(cfg.symbol).add("b1")  # from an earlier timed-out cancel
    bot._redis = MagicMock()
    bot._redis.set = AsyncMock(side_effect=ConnectionError("redis down"))
    bot._cancel_order = AsyncMock(return_value=True)
    assert await bot._cancel_and_book_buy(cfg, state, 9_000.0, "b1") is False
    assert "b1" in bot._uncertain(cfg.symbol)


@pytest.mark.asyncio
async def test_confirmed_buy_cancel_is_noted_for_running_syncs():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_000.0: "b1"}
    running = set()
    bot._sync_cancel_sets.append((cfg.symbol, running))
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._cancel_and_book_buy(cfg, state, 9_000.0, "b1")
    assert "b1" in running


@pytest.mark.asyncio
async def test_sync_never_infers_ownership_from_price():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg, owned=())
    bot._uncertain_submissions.append(
        {"symbol": "BNBTHB", "side": "BUY", "price": 9_700.0, "at": real_grid_bot.time.time() - 5}
    )
    bot._http = MagicMock()
    bot._http.get = AsyncMock(
        return_value=_sync_resp([{"orderId": "x", "status": "NEW", "price": "9700", "side": "BUY"}])
    )
    await bot._sync_open_orders_pass(cfg, state, set())
    assert "x" not in bot._owned(cfg.symbol)


@pytest.mark.asyncio
async def test_confirmed_cancel_frees_its_slot_in_the_same_tick():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    state.active_buys = {9_800.0: "b1"}
    bot._open_buy_ids["BNBTHB"] = {"b1"}
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._cancel_and_book_buy(cfg, state, 9_800.0, "b1")
    assert bot._open_buy_count("BNBTHB", state) == 0


@pytest.mark.asyncio
async def test_over_cap_counts_order_ids():
    cfg = _cfg_for("BNBTHB", grid_levels=1)
    bot, state = _bot(cfg, owned=("b1",))
    state.active_buys = {9_700.0: "b1"}
    bot._open_buy_ids["BNBTHB"] = {"b1", "m1"}  # manual order at the same price
    bot._cancel_order = AsyncMock(return_value=True)
    bot._final_executed_qty = AsyncMock(return_value=0.0)
    _journal(bot)
    await bot._reprice_on_regime_switch(cfg, state, "normal", "normal")
    bot._cancel_order.assert_awaited_once_with(cfg.symbol, "b1", close_journal=False)


@pytest.mark.asyncio
async def test_sync_records_the_request_time_not_the_response_time():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    times = iter([1000.0, 2000.0, 2000.0, 2000.0])
    real_time = real_grid_bot.time.time
    real_grid_bot.time.time = lambda: next(times, 2000.0)
    try:
        bot._http = MagicMock()
        bot._http.get = AsyncMock(return_value=_sync_resp([]))
        await bot._sync_open_orders_pass(cfg, state, set())
    finally:
        real_grid_bot.time.time = real_time
    assert bot._last_sync_ok["BNBTHB"] == 1000.0


@pytest.mark.asyncio
async def test_sub_baht_stop_loss_keeps_its_decimal_price():
    cfg = _cfg_for("VELOTHB")
    bot, state = _bot(cfg)
    state.lot_qty = {0.13: 100.0}
    state.filled_buy_prices = {0.13: 0.13} if hasattr(state, "filled_buy_prices") else {}
    sent = []

    async def place(cfg_, state_, side, price, quantity=None):
        sent.append((side, price))
        return False

    bot._place_grid_order = AsyncMock(side_effect=place)
    await bot._check_stop_loss(cfg, state, 0.11)
    assert sent, "stop-loss should fire"
    assert all(p > 0 for _, p in sent)


@pytest.mark.asyncio
async def test_buy_cap_counts_order_ids_not_prices():
    cfg = _cfg_for("BNBTHB", buy_only=True, grid_levels=2, max_open_orders=10)
    bot, state = _bot(cfg)
    now = real_grid_bot.time.time()
    bot._http = MagicMock()
    bot._http.get = AsyncMock(
        return_value=_sync_resp(
            [
                {"orderId": "b1", "status": "NEW", "price": "9700", "side": "BUY", "time": int(now * 1000)},
                {"orderId": "m1", "status": "NEW", "price": "9700", "side": "BUY", "time": int(now * 1000)},
            ]
        )
    )
    await bot._sync_open_orders_pass(cfg, state, set())
    assert len(state.active_buys) == 1  # two orders, one price key
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_not_awaited()


# ── review: mark-to-market round ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_buy_slot_is_rechecked_right_before_the_post():
    cfg = _cfg_for("BNBTHB", grid_levels=2)
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BNBTHB")
    bot.states[cfg.symbol] = state
    state.active_buys = {9_800.0: "b1"}

    async def can_buy(*a, **k):
        cfg.grid_levels = 1  # lowered while the placement awaited balances
        return True

    bot._can_place_buy = AsyncMock(side_effect=can_buy)
    bot._fetch_balances = AsyncMock(return_value={"THB": 10_000.0, "BNB": 0.0})
    bot._risk = MagicMock()
    bot._risk.check_order_allowed = MagicMock(return_value=(True, ""))
    bot._risk.config.max_open_orders = 10
    bot._http = MagicMock()
    bot._http.post = AsyncMock()
    assert await bot._place_grid_order(cfg, state, "BUY", 9_600.0) is False
    bot._http.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_restored_regime_is_applied_before_the_first_stale_check():
    import json

    cfg = _cfg_for("SOLTHB")
    bot = RealGridBot(configs=[cfg])
    bot.states[cfg.symbol] = RealGridState(symbol="SOLTHB")
    base_stale = cfg.stale_threshold_pct
    data = {"active_buys": {}, "active_sells": {}, "regime": "high_vol"}

    class R:
        async def get(self, key):
            return json.dumps(data)

    bot._redis = R()
    assert await bot._load_state("SOLTHB")
    assert cfg.stale_threshold_pct == pytest.approx(base_stale * 1.5)


# ── review: second mark-to-market round ────────────────────────────────────


@pytest.mark.asyncio
async def test_no_new_buy_before_the_first_successful_sync():
    cfg = _cfg_for("BNBTHB", buy_only=True)
    bot, state = _bot(cfg)
    del bot._last_sync_ok[cfg.symbol]  # e.g. restart without Redis, open-orders 502
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    bot._place_grid_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_sells_are_still_placed_before_the_first_sync():
    cfg = _cfg_for("BNBTHB", buy_only=False)
    bot, state = _bot(cfg)
    del bot._last_sync_ok[cfg.symbol]
    bot._add_to_lot(state, 9_500.0, cfg.order_size)  # a lot the grid bought
    await bot._place_grid_levels(cfg, state, price=10_000.0, spacing=300.0)
    assert [c.args[2] for c in bot._place_grid_order.await_args_list] == ["SELL"]


def test_lowering_grid_levels_applies_the_regime_cap_at_once():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg)
    bot.update_config("BNBTHB", grid_levels=4)  # operator base
    bot._apply_regime_adjustment(cfg, state, "high_vol")  # 4 -> 3
    assert cfg.grid_levels == 3
    bot.update_config("BNBTHB", grid_levels=3)  # high_vol -> 2, immediately
    assert cfg.grid_levels == 2


def test_constructed_config_override_is_the_regime_base():
    cfg = _cfg_for("ETHTHB", grid_spacing_pct=6.0)
    bot = RealGridBot(configs=[cfg])
    assert bot.get_config("ETHTHB")["grid_spacing_pct"] == pytest.approx(6.0)
    bot._apply_regime_adjustment(cfg, RealGridState(symbol="ETHTHB"), "low_vol")
    assert cfg.grid_spacing_pct == pytest.approx(6.0 * 0.67)


def test_changing_spacing_regrids_own_buys():
    cfg = _cfg_for("BNBTHB")
    bot, state = _bot(cfg, owned=("b1",))
    state.active_buys = {9_700.0: "b1", 9_500.0: "manual"}
    bot.update_config("BNBTHB", grid_spacing_pct=4.0)
    assert bot._pending_regrid["BNBTHB"] == {"b1"}


@pytest.mark.asyncio
async def test_contain_settles_uncertain_buy_cancels_before_reporting(monkeypatch):
    cfg = _cfg_for("BNBTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BNBTHB")
    bot.states[cfg.symbol] = state
    state.active_buys = {9_700.0: "b1"}
    bot._uncertain("BNBTHB").add("b1")
    bot._order_status = AsyncMock(return_value=None)  # cannot read it
    # Reuse contain() only for the settlement step: stub the rest of the drain.
    result = {"go_bot_stopped": True, "inflight_settled": True, "failed": [], "unreconciled": [], "uncertain": []}
    await bot._settle_uncertain_buy_cancels(result)
    assert result["unreconciled"] == [{"symbol": "BNBTHB", "orderId": "b1", "reason": "uncertain_cancel"}]
    bot._order_status = AsyncMock(return_value={"status": "CANCELED", "executedQty": "0.002"})
    bot._final_executed_qty = AsyncMock(return_value=0.002)
    bot._book_buy_fill = MagicMock()
    bot._journal = MagicMock()
    bot._journal.record_exit = AsyncMock()
    result["unreconciled"] = []
    await bot._settle_uncertain_buy_cancels(result)
    assert result["unreconciled"] == []
    bot._book_buy_fill.assert_called_once()
    assert "b1" not in bot._uncertain("BNBTHB")
