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


def pinned(order: dict, account: str | None) -> dict:
    """``order`` for the account its balance was read from: the backend refuses
    it when the exchange or its keys changed since."""
    return {**order, "account": account} if account else order


async def held_by_go_bot(http, backend: str, base_asset: str, locked: float = 0.0, buying: bool = True, account: str | None = None, other_keys: list | None = None) -> float:
    """How much of the free ``base_asset`` is the Go bot's; infinity when not known, so
    that the caller sells nothing now. ``buying`` counts what its open buys may
    still bring. Read the balances BEFORE this: a buy that
    fills in between is then in neither, or in both.

    ``locked`` is what the same balance read shows as locked: a sell of the Go
    bot has its coins there, until the exchange ends that order. ``account`` is
    the account of that read (exchange:keys); ``other_keys`` are
    the main keys the backend proved to be of another account: coins
    bought with them are not here."""
    try:
        resp = await http.get(f"{backend}/api/bot/status")
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        status = resp.json()
        if status.get("held_unknown"):
            raise RuntimeError("the backend cannot read its positions")
        exchange = account.split(":")[0] if account else status.get("exchange")
        mine = [
            held
            for held in status.get("held_coins") or []
            if _base(held["symbol"]) == base_asset and held.get("exchange") in (None, "", exchange)
            and held.get("keys") not in (other_keys or [])
        ]
        total = sum(float(held["quantity"]) + (float(held.get("buying") or 0) if buying else 0.0) for held in mine)
        return total - min(locked, sum(float(held.get("selling") or 0) for held in mine))
    except Exception as e:
        logger.warning("Coins of the Go bot not known, no %s is sold now: %s", base_asset, e)
        return math.inf


async def left_positions(redis, bot: str, traded: set, sold: bool) -> list:
    """Coins the ``dca`` or ``trend`` bot saved for symbols it no longer trades:
    once a symbol is added again the bot goes on with them, on the next account.
    ``sold`` is the owner's word that they are gone."""
    holding = []
    for key in (await redis.keys(f"{bot}_bot:*:state")) if redis else []:
        symbol = (key.decode() if isinstance(key, bytes) else key).split(":")[1]
        if symbol in traded:
            continue
        saved = {
            (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
            for k, v in (await redis.hgetall(key)).items()
        }
        if bot == "trend":
            held, gone = float(saved.get("position_base", 0)), {"position_base": "0.0", "position_cost_thb": "0.0", "entry_price": "0.0"}
        else:
            bought = saved.get("total_bought_base", "0")
            held, gone = float(bought) - float(saved.get("total_sold_base", 0)), {"total_sold_base": bought}
        if held <= 1e-9:
            continue
        if sold:
            await redis.hset(key, mapping=gone)
        else:
            holding.append(f"{bot} {symbol} (no longer traded)")
    return holding
