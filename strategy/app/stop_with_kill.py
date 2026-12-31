"""The part of the DCA and trend bots that the kill switch needs: no order goes
out after a halt, and orders still on their way are known."""

import asyncio
import logging
import time

logger = logging.getLogger(__name__)


class BotHalted(RuntimeError):
    """The bot was stopped before its order was sent."""


class StopsWithKill:
    _running = False
    _sending = 0
    # Symbols of orders whose result the loop has not saved yet.
    _unsaved: frozenset = frozenset()
    _saving = None
    # Orders without a clear answer: they may show up at the exchange later.
    _unsure_orders: tuple = ()

    def halt(self) -> None:
        """Send no more orders. The loops end at their next turn."""
        if self._running:
            logger.warning("%s halted by the kill switch", type(self).__name__)
        self._running = False

    async def _send_order(self, url: str, order: dict):
        """POST ``order`` to ``url``, unless the bot was halted meanwhile."""
        if not self._running:
            raise BotHalted("the bot was stopped, order not sent")
        self._sending += 1
        self._unsaved |= {order["symbol"]}
        clear = False
        try:
            resp = await self._http.post(url, json=order)
            clear = resp.status_code < 500
            return resp
        finally:
            self._sending -= 1
            if not clear:
                self._unsure_orders = (*self._unsure_orders, {"symbol": order["symbol"], "side": order["side"], "at": time.time()})

    @property
    def mid_trade(self) -> bool:
        """The loop may still change and save its books."""
        return bool(self._running or self._sending or self._unsaved)

    async def save_unsaved(self) -> None:
        """Save what a stopped loop could not. The books in memory are right."""
        # One at a time: a slow save must not land after a later request changed the books.
        self._saving = self._saving or asyncio.Lock()
        async with self._saving:
            if self._running or self._sending:
                return
            for symbol in self._unsaved:
                if await self._save_state(symbol):
                    self._unsaved -= {symbol}

    async def orders_sent(self, timeout: float) -> bool:
        """Wait until no order is on its way. False on timeout."""
        deadline = time.monotonic() + timeout
        while self._sending > 0:
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.01)
        return True

    def unsure_orders(self, grace: float) -> list:
        """Orders without a clear answer that the exchange may still not list."""
        self._unsure_orders = tuple(u for u in self._unsure_orders if time.time() - u["at"] < grace)
        return [dict(u) for u in self._unsure_orders]
