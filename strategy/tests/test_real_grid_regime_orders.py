"""RealGrid order handling across regime switches (registry CR-01-10).

Spec:
- BUYs never exceed grid_levels: a BUY still open at another price counts.
- On a regime switch (not into extreme, which halts), open BUYs are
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


def _cfg_for(symbol, **over):
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    kw = {k: v for k, v in defaults.items() if hasattr(RealGridConfig, k)}
    kw.update(over)
    return RealGridConfig(symbol=symbol, **kw)


def _bot(cfg):
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol=cfg.symbol)
    bot.states[cfg.symbol] = state
    bot._place_grid_order = AsyncMock()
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
    cfg = _cfg_for(symbol)
    bot, state = _bot(cfg)
    bot._apply_regime_adjustment(cfg, state, regime)
    price = 1_000_000.0
    spacing_pct = bot._apply_fee_floor(cfg, cfg.grid_spacing_pct)
    bot._note_grid_extent(cfg, spacing_pct)
    state.active_buys = {
        price * (1 - spacing_pct * level / 100.0): f"b{level}" for level in range(1, cfg.grid_levels + 1)
    }
    state.order_times = {oid: real_grid_bot.time.time() for oid in state.active_buys.values()}
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._cancel_stale_orders(cfg, state, price)
    bot._cancel_order.assert_not_awaited()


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
    bot.update_config("BNBTHB", grid_levels=2.5)
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.grid_levels == 2
