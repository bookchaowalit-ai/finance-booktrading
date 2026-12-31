"""Coins the Go bot holds on the shared exchange account.

The Go bot protects what it bought with a stop-loss, which can only sell coins
that are free. The strategy bots trade the same account, so they leave those
coins out of what they may sell.
"""

import logging
import math

logger = logging.getLogger(__name__)

QUOTES = ("THB", "USDT", "BUSD", "BTC")


def _base(symbol: str) -> str:
    for quote in QUOTES:
        if symbol.endswith(quote):
            return symbol[: -len(quote)]
    return symbol


async def held_by_go_bot(http, backend: str, base_asset: str, buying: bool = True) -> float:
    """How much of ``base_asset`` the Go bot needs; infinity when not known, so
    that the caller sells nothing now. ``buying`` counts what its open buys may
    still bring. Read the balances BEFORE this: a buy that
    fills in between is then in neither, or in both."""
    try:
        resp = await http.get(f"{backend}/api/bot/status")
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        status = resp.json()
        if status.get("held_unknown"):
            raise RuntimeError("the backend cannot read its positions")
        exchange = status.get("exchange")
        return sum(
            float(held["quantity"]) + (float(held.get("buying") or 0) if buying else 0.0)
            for held in status.get("held_coins") or []
            if _base(held["symbol"]) == base_asset and held.get("exchange") in (None, "", exchange)
        )
    except Exception as e:
        logger.warning("Coins of the Go bot not known, no %s is sold now: %s", base_asset, e)
        return math.inf
