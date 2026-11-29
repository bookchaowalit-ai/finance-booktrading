"""RealGridBot._detect_regime and _apply_regime_adjustment (registry CR-01-10)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

import app.real_grid_bot as real_grid_bot
from app.real_grid_bot import RealGridBot, RealGridConfig, RealGridState


def _kline(i, o, h, low, c):
    return [i * 3_600_000, str(o), str(h), str(low), str(c), "1.0"]


def _bot(klines, status=200):
    cfg = RealGridConfig(symbol="BTCTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BTCTHB")
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = klines
    bot._http = MagicMock()
    bot._http.get = AsyncMock(return_value=resp)
    return bot, cfg, state


def _calm(n, start=0):
    return [_kline(start + i, 100.0, 100.1, 99.9, 100.0) for i in range(n)]


@pytest.mark.asyncio
async def test_spike_after_calm_is_extreme():
    klines = [*_calm(60), _kline(60, 100.0, 110.0, 90.0, 100.0)]
    bot, cfg, state = _bot(klines)
    assert await bot._detect_regime(cfg, state) == "extreme"
    assert state.atr_percentile >= 90.0
    assert state.regime_history[-1] == "extreme"


@pytest.mark.asyncio
async def test_calm_after_noise_is_low_vol():
    noisy = [_kline(i, 100.0, 106.0, 94.0, 105.0 if i % 2 else 95.0) for i in range(40)]
    klines = noisy + _calm(30, start=40)
    bot, cfg, state = _bot(klines)
    assert await bot._detect_regime(cfg, state) == "low_vol"
    assert state.atr_percentile < 25.0


@pytest.mark.asyncio
async def test_too_little_history_falls_back_to_normal():
    bot, cfg, state = _bot(_calm(10))
    assert await bot._detect_regime(cfg, state) == "normal"


@pytest.mark.asyncio
async def test_http_error_falls_back_to_normal():
    bot, cfg, state = _bot(_calm(60), status=500)
    assert await bot._detect_regime(cfg, state) == "normal"


@pytest.mark.asyncio
async def test_exception_falls_back_to_normal():
    bot, cfg, state = _bot(_calm(60))
    bot._http.get = AsyncMock(side_effect=RuntimeError("network down"))
    assert await bot._detect_regime(cfg, state) == "normal"


@pytest.mark.asyncio
async def test_75th_to_90th_percentile_is_high_vol():
    """REGIME_THRESHOLDS["high_vol"] is 75 (was 90 == extreme, a dead branch)."""
    widths = [0.5 + 1.5 * i / 88 if i <= 88 else 1.8 for i in range(100)]
    klines = [_kline(i, 100.0, 100.0 + w, 100.0 - w, 100.0) for i, w in enumerate(widths)]
    bot, cfg, state = _bot(klines)
    regime = await bot._detect_regime(cfg, state)
    assert 75.0 <= state.atr_percentile < 90.0
    assert regime == "high_vol"


def test_high_vol_adjustment_does_not_compound_across_ticks():
    cfg = RealGridConfig(
        symbol="ETHTHB",
        **{k: v for k, v in real_grid_bot.SYMBOL_DEFAULTS["ETHTHB"].items() if hasattr(RealGridConfig, k)},
    )
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="ETHTHB")
    defaults = real_grid_bot.SYMBOL_DEFAULTS["ETHTHB"]
    base_min = defaults.get("min_spacing_pct", 1.0)
    base_spacing = defaults.get("grid_spacing_pct", 1.5)
    base_levels = defaults.get("grid_levels", 2)
    for _ in range(5):  # regime detection runs every tick
        bot._apply_regime_adjustment(cfg, state, "high_vol")
    floor = max(real_grid_bot.MIN_PROFITABLE_SPACING_PCT, base_min)
    assert cfg.min_spacing_pct == pytest.approx(floor * 1.5)
    assert cfg.grid_spacing_pct == pytest.approx(base_spacing * 1.5)
    assert cfg.grid_levels == max(base_levels - 1, 1)
    assert not state.halted


def test_high_vol_after_low_vol_drops_the_tightening():
    cfg = RealGridConfig(
        symbol="ETHTHB",
        **{k: v for k, v in real_grid_bot.SYMBOL_DEFAULTS["ETHTHB"].items() if hasattr(RealGridConfig, k)},
    )
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="ETHTHB")
    defaults = real_grid_bot.SYMBOL_DEFAULTS["ETHTHB"]
    base_spacing, base_min = defaults.get("grid_spacing_pct", 1.5), defaults.get("min_spacing_pct", 1.0)
    bot._apply_regime_adjustment(cfg, state, "low_vol")
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.grid_spacing_pct == pytest.approx(base_spacing * 1.5)
    floor = max(real_grid_bot.MIN_PROFITABLE_SPACING_PCT, base_min)
    assert cfg.min_spacing_pct == pytest.approx(min(floor * 1.5, max(floor, cfg.max_spacing_pct)))
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.min_spacing_pct == pytest.approx(base_min)


@pytest.mark.parametrize("symbol", ["BNBTHB", "ETHTHB"])
def test_high_vol_widens_the_spacing_used_for_orders(symbol):
    """Fixed-spacing pairs place orders at grid_spacing_pct; ATR pairs are
    floored at min_spacing_pct. high_vol must widen both, by 1.5x default."""
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    cfg = RealGridConfig(symbol=symbol, **{k: v for k, v in defaults.items() if hasattr(RealGridConfig, k)})
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol=symbol)

    bot._apply_regime_adjustment(cfg, state, "normal")
    normal_fixed = bot._apply_fee_floor(cfg, cfg.grid_spacing_pct)
    normal_floor = bot._apply_fee_floor(cfg, 0.0)

    for _ in range(3):
        bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert bot._apply_fee_floor(cfg, cfg.grid_spacing_pct) == pytest.approx(normal_fixed * 1.5)
    assert bot._apply_fee_floor(cfg, 0.0) >= normal_floor * 1.5 - 1e-9


def _cfg_for(symbol):
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    return RealGridConfig(symbol=symbol, **{k: v for k, v in defaults.items() if hasattr(RealGridConfig, k)})


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", sorted(real_grid_bot.SYMBOL_DEFAULTS))
@pytest.mark.parametrize("regime", ["normal", "high_vol", "low_vol"])
async def test_fresh_grid_order_is_not_cancelled_as_stale(symbol, regime):
    """An order placed one grid step away must survive the next tick at the
    same price; otherwise the bot cancels and re-places it every tick."""
    cfg = _cfg_for(symbol)
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol=symbol)
    for _ in range(2):  # two ticks in the regime
        bot._apply_regime_adjustment(cfg, state, regime)
    price = 1_000_000.0
    spacing_pct = bot._apply_fee_floor(cfg, cfg.grid_spacing_pct)
    buy = int(price * (1 - spacing_pct / 100.0))
    state.active_buys = {buy: "order-1"}
    state.order_times = {"order-1": real_grid_bot.time.time()}
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._cancel_stale_orders(cfg, state, price)
    bot._cancel_order.assert_not_awaited()
    assert state.active_buys == {buy: "order-1"}


def test_stale_threshold_returns_to_default_after_high_vol():
    cfg = _cfg_for("BNBTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BNBTHB")
    default = real_grid_bot.SYMBOL_DEFAULTS["BNBTHB"]["stale_threshold_pct"]
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.stale_threshold_pct == pytest.approx(default * 1.5)
    for regime in ("low_vol", "normal"):
        bot._apply_regime_adjustment(cfg, state, "high_vol")
        bot._apply_regime_adjustment(cfg, state, regime)
        assert cfg.stale_threshold_pct == pytest.approx(default)


def test_unknown_symbol_stale_threshold_does_not_compound():
    cfg = RealGridConfig(symbol="NEWTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="NEWTHB")
    for _ in range(4):
        bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.stale_threshold_pct == pytest.approx(RealGridConfig.stale_threshold_pct * 1.5)


def test_user_set_stale_threshold_survives_regime_ticks():
    cfg = _cfg_for("BNBTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="BNBTHB")
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert bot.update_config("BNBTHB", stale_threshold_pct=1.2, grid_spacing_pct=1.0)
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.stale_threshold_pct == pytest.approx(1.2)
    assert cfg.grid_spacing_pct == pytest.approx(1.0)
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.stale_threshold_pct == pytest.approx(1.8)
    assert cfg.grid_spacing_pct == pytest.approx(1.5)
    bot._apply_regime_adjustment(cfg, state, "normal")
    assert cfg.stale_threshold_pct == pytest.approx(1.2)


@pytest.mark.parametrize("symbol", ["ASTERTHB", "ETHTHB"])
def test_low_vol_does_not_depend_on_the_previous_regime(symbol):
    a = _cfg_for(symbol)
    b = _cfg_for(symbol)
    bot = RealGridBot(configs=[a, b])
    sa, sb = RealGridState(symbol=symbol), RealGridState(symbol=symbol)
    bot._apply_regime_adjustment(a, sa, "normal")
    bot._apply_regime_adjustment(a, sa, "low_vol")
    bot._apply_regime_adjustment(b, sb, "high_vol")
    bot._apply_regime_adjustment(b, sb, "low_vol")
    for key in ("grid_spacing_pct", "min_spacing_pct", "grid_levels", "stale_threshold_pct"):
        assert getattr(a, key) == pytest.approx(getattr(b, key)), key


def test_high_vol_floor_respects_the_atr_ceiling():
    cfg = _cfg_for("ETHTHB")
    cfg.max_spacing_pct = 1.2
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="ETHTHB")
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    assert cfg.min_spacing_pct <= max(1.2, real_grid_bot.MIN_PROFITABLE_SPACING_PCT) + 1e-9


@pytest.mark.asyncio
async def test_sub_baht_sell_is_not_cancelled_by_rounding():
    """ASTERTHB trades near 20 THB: integer-rounded bounds cut a fresh SELL."""
    cfg = _cfg_for("ASTERTHB")
    bot = RealGridBot(configs=[cfg])
    state = RealGridState(symbol="ASTERTHB")
    bot._apply_regime_adjustment(cfg, state, "high_vol")
    price = 20.10
    sell = round(price * (1 + bot._apply_fee_floor(cfg, cfg.grid_spacing_pct) / 100.0), 2)
    state.active_sells = {sell: "sell-1"}
    state.order_times = {"sell-1": real_grid_bot.time.time()}
    bot._cancel_order = AsyncMock(return_value=True)
    await bot._cancel_stale_orders(cfg, state, price)
    bot._cancel_order.assert_not_awaited()


@pytest.mark.parametrize("symbol", sorted(real_grid_bot.SYMBOL_DEFAULTS))
def test_normal_regime_matches_the_previous_reset_values(symbol):
    """normal must keep resetting to the values it always used, so the
    regime refactor does not change trading in normal conditions."""
    defaults = real_grid_bot.SYMBOL_DEFAULTS[symbol]
    cfg = _cfg_for(symbol)
    bot = RealGridBot(configs=[cfg])
    bot._apply_regime_adjustment(cfg, RealGridState(symbol=symbol), "normal")
    assert cfg.grid_levels == defaults.get("grid_levels", 2)
    assert cfg.grid_spacing_pct == pytest.approx(defaults.get("grid_spacing_pct", 1.5))
    assert cfg.min_spacing_pct == pytest.approx(defaults.get("min_spacing_pct", 1.0))


def test_config_update_before_the_first_regime_tick_is_kept():
    cfg = _cfg_for("BNBTHB")
    bot = RealGridBot(configs=[cfg])
    assert bot.update_config("BNBTHB", stale_threshold_pct=1.2)
    bot._apply_regime_adjustment(cfg, RealGridState(symbol="BNBTHB"), "normal")
    assert cfg.stale_threshold_pct == pytest.approx(1.2)
