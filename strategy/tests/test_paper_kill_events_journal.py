"""Kill-switch events and the durable trade journal (post-mortem actions 4-5)."""

import json
import time

import pytest

import app.polymarket.paper_bot as paper_bot
from app.polymarket.paper_bot import PaperPosition, PolymarketPaperBot


def _pos(pid, size=5.0, entry=0.5, current=0.5, pnl=0.0):
    return PaperPosition(
        position_id=pid,
        market_id=f"m_{pid}",
        question="q?",
        side="YES",
        entry_price=entry,
        current_price=current,
        size_usdc=size,
        shares=size / entry,
        entry_time=time.time() - 60,
        last_update_time=time.time(),
        pnl=pnl,
        signals=["mispricing"],
    )


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setenv("POLY_JOURNAL_PATH", str(tmp_path / "journal.jsonl"))
    b = PolymarketPaperBot()
    b.positions = {}
    b.bankroll = 100.0
    b.peak_bankroll = 100.0
    b.peak_equity = 100.0
    return b


def _lines(bot):
    with open(bot.journal_path) as f:
        return [json.loads(line) for line in f if line.strip()]


def test_kill_records_a_full_event(bot):
    bot.positions["p"] = _pos("p", current=0.3)
    bot.bankroll -= 5.0
    bot._trigger_kill_switch("Consecutive losses: 3 (max: 3)", rule="consecutive_losses")
    ev = bot.kill_events[-1]
    assert ev["rule"] == "consecutive_losses"
    assert ev["reason"].startswith("Consecutive losses")
    for key in (
        "at",
        "cash",
        "equity",
        "peak_equity",
        "deployed_usdc",
        "drawdown_pct",
        "open_positions",
        "recent_trades",
        "daily_pnl",
        "consecutive_losses",
        "api_failures",
    ):
        assert key in ev, key
    assert ev["open_positions"][0]["position_id"] == "p"
    assert _lines(bot)[-1]["event"] == "kill_switch"


def test_every_kill_rule_is_named(bot):
    bot._check_drawdown()  # no drawdown: no event
    assert bot.kill_events == []
    bot.positions["p"] = _pos("p", current=0.1)
    bot.bankroll -= 5.0
    bot.peak_equity = 100.0
    bot.positions["q"] = _pos("q", size=10.0, current=0.1)
    bot.bankroll -= 10.0
    bot._check_drawdown()
    assert bot.kill_events[-1]["rule"] == "max_drawdown"


def test_a_second_trigger_while_active_is_not_a_new_event(bot):
    bot._trigger_kill_switch("first", rule="daily_loss")
    bot._trigger_kill_switch("second", rule="api_failures")
    assert len(bot.kill_events) == 1


def test_reset_is_journaled(bot):
    bot._trigger_kill_switch("x", rule="daily_loss")
    bot.reset_kill_switch()
    assert _lines(bot)[-1]["event"] == "kill_reset"


def test_trades_are_appended_to_the_journal(bot):
    pos = _pos("t", pnl=1.25)
    bot.positions["t"] = pos
    bot._journal_trade("CLOSE", pos, reason="take_profit")
    line = _lines(bot)[-1]
    assert line["event"] == "trade"
    assert line["action"] == "CLOSE"
    assert line["position_id"] == "t"
    assert line["pnl"] == pytest.approx(1.25)
    assert line["signals"] == ["mispricing"]


def test_journal_failures_never_break_trading(bot, monkeypatch):
    monkeypatch.setattr(bot, "journal_path", "/proc/definitely/not/writable.jsonl")
    bot._trigger_kill_switch("x", rule="daily_loss")  # must not raise
    assert bot._kill_switch_active is True


@pytest.mark.asyncio
async def test_kill_events_survive_a_restart(bot):
    store = {}

    class R:
        async def set(self, k, v):
            store[k] = v

        async def get(self, k):
            return store.get(k)

    bot._redis = R()
    bot._trigger_kill_switch("x", rule="daily_loss")
    await bot._save_state()
    fresh = PolymarketPaperBot()
    fresh._redis = R()
    assert await fresh._restore_state()
    assert fresh.kill_events[-1]["rule"] == "daily_loss"


def test_status_exposes_the_last_kill_event(bot):
    bot._trigger_kill_switch("x", rule="daily_loss")
    assert bot.get_performance()["kill_switch"]["last_event"]["rule"] == "daily_loss"


def test_default_journal_path_is_under_data():
    assert paper_bot.DEFAULT_JOURNAL_PATH.endswith("poly_paper_journal.jsonl")


def test_redis_overlays_keep_the_last_kill_event():
    from app.polymarket.state import overlay_paper_performance, overlay_paper_status

    state = {"kill_switch_active": True, "kill_events": [{"rule": "daily_loss"}], "positions": {}}
    assert overlay_paper_performance({}, state)["kill_switch"]["last_event"]["rule"] == "daily_loss"
    assert overlay_paper_status({}, state)["kill_switch"]["last_event"]["rule"] == "daily_loss"


def test_open_is_journaled_after_the_stake_is_taken():
    """cash_after of an OPEN line is the cash after the stake was deducted."""
    import inspect

    src = inspect.getsource(PolymarketPaperBot._maybe_enter)
    assert src.index("self.bankroll -= size") < src.index('self._journal_trade("OPEN", position)')


@pytest.mark.asyncio
async def test_drawdown_waits_for_a_fully_priced_book(bot):
    bot.positions["a"] = _pos("a")
    bot.positions["b"] = _pos("b")
    bot.bankroll -= 10.0
    events = [{"markets": [{"conditionId": "m_a", "outcomePrices": '["0.8", "0.2"]'}]}]  # b missing
    bot._check_exit = lambda pos: _noop()
    await bot._update_positions(events)
    assert bot.peak_equity == pytest.approx(100.0)  # no peak from a half-priced book


async def _noop():
    return None


@pytest.mark.asyncio
async def test_held_markets_missing_from_the_scan_are_fetched(bot, monkeypatch):
    bot.positions["a"] = _pos("a")
    captured = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"conditionId": "m_a", "outcomePrices": '["0.7", "0.3"]', "closed": True}]

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            captured["url"], captured["params"] = url, params
            return Resp()

    monkeypatch.setattr(paper_bot.httpx, "AsyncClient", Client)
    extra = await bot._fetch_held_markets([{"markets": []}])
    assert captured["url"].endswith("/markets")
    assert ("condition_ids", "m_a") in captured["params"]
    assert extra[0]["markets"][0]["conditionId"] == "m_a"


def test_reading_status_never_moves_the_equity_peak(bot):
    bot.positions["up"] = _pos("up", current=0.8)  # only the rising side priced
    bot.bankroll -= 5.0
    bot.get_performance()
    bot.get_status()
    assert bot.peak_equity == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_held_markets_are_priced_even_when_the_allowlist_drops_them(bot, monkeypatch):
    bot.positions["a"] = _pos("a")
    bot.bankroll -= 5.0
    held = [{"markets": [{"conditionId": "m_a", "outcomePrices": '["0.9", "0.1"]'}]}]
    bot._fetch_events = lambda: _ret([{"title": "other", "markets": []}])
    bot._fetch_held_markets = lambda events: _ret(held)
    bot._filter_events = lambda events: []  # allowlist keeps nothing
    seen = {}

    async def update(events):
        seen["events"] = events

    bot._update_positions = update
    bot._fetch_crypto_snapshot = lambda: _ret(None)
    bot._fetch_news_headlines = lambda: _ret(None)
    try:
        await bot._scan_and_trade()
    except Exception:
        pass
    assert any(m.get("conditionId") == "m_a" for e in seen.get("events", []) for m in e.get("markets", []))


async def _ret(value):
    return value
