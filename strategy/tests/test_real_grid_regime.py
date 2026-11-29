"""RealGridBot._detect_regime: ATR-percentile volatility regime (registry CR-01-10).

Behaviour is pinned as it is; these tests change no trading logic.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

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
async def test_known_defect_high_vol_is_never_returned():
    """Docstring says 75-90th percentile is high_vol, but REGIME_THRESHOLDS
    sets high_vol to 90 (== extreme), so the bot reports normal there.
    Pinned so a fix is a deliberate, reviewed change (factor registry CR-01-10)."""
    widths = [0.5 + 1.5 * i / 88 if i <= 88 else 1.8 for i in range(100)]
    klines = [_kline(i, 100.0, 100.0 + w, 100.0 - w, 100.0) for i, w in enumerate(widths)]
    bot, cfg, state = _bot(klines)
    regime = await bot._detect_regime(cfg, state)
    assert 75.0 <= state.atr_percentile < 90.0
    assert regime == "normal"
