"""Daily portfolio engine of the quant desk: point-in-time universe, real costs, delistings, funding.

Research only, no orders. The rules it implements are fixed in ``registry/PREREGISTRATION.md``.

Conventions
* Day i runs from close i-1 to close i. A target read at close t trades at close t + lag and earns from
  day t + lag + 1.
* A weight is a signed fraction of equity. Weights drift with prices between trades; the cost of a trade
  is charged on the change against the drifted weight.
* An instrument is one unbroken run of daily bars. When it ends while held, it is closed the next day at
  its last close with a 10 % haircut against the position, long or short.
* The funding rates of a day are summed and applied to the notional at the previous close. The exchange uses the mark
  price of each settlement, so a day with a big move is off by that move times the rate. A missing rate counts as zero.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
import statistics
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

DELIST_HAIRCUT = 0.10
FEE = {"spot": 0.0010, "perp": 0.0005}
MAX_SLIPPAGE = 0.0025
MIN_HISTORY = 90
VOLUME_DAYS = 30
SETTLEMENTS = 3  # funding is paid at least every eight hours; a day with fewer payments is not complete
EPOCH = "2017-08-01"


@dataclass
class Inst:
    """One unbroken run of daily bars; ``start`` is the calendar index of its first bar."""

    market: str
    symbol: str
    start: int
    close: list[float] = field(default_factory=list)
    volume: list[float] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.start + len(self.close) - 1

    def has(self, i: int) -> bool:
        return self.start <= i <= self.end

    def px(self, i: int) -> float:
        # A negative index would silently read the end of the list, i.e. the future.
        if not self.has(i):
            raise IndexError(f"{self.symbol} has no bar on day {i}")
        return self.close[i - self.start]

    def closes(self, i: int, n: int) -> list[float] | None:
        """The n closes ending at day i, or None when the run is shorter."""
        lo = i - self.start - n + 1
        return self.close[lo : i - self.start + 1] if lo >= 0 and self.has(i) else None

    def median_volume(self, i: int, n: int = VOLUME_DAYS) -> float:
        k = i - self.start + 1
        return statistics.median(self.volume[max(0, k - n) : k])


@dataclass
class Market:
    days: list[str]
    spot: list[Inst]
    perp: list[Inst]
    funding: dict[str, dict[int, float]]
    macro: dict[str, tuple[list[int], list[float]]]
    fingerprint: str = ""
    partial: dict[str, set[int]] = field(default_factory=dict)  # days with fewer funding payments than SETTLEMENTS

    def __post_init__(self) -> None:
        self.index = {d: i for i, d in enumerate(self.days)}
        self._by = {}
        for inst in [*self.spot, *self.perp]:
            self._by.setdefault((inst.market, inst.symbol), []).append(inst)
        self._ranked: dict[int, list[Inst]] = {}

    def find(self, market: str, symbol: str, i: int) -> Inst | None:
        return next((x for x in self._by.get((market, symbol), ()) if x.has(i)), None)

    def ranked(self, i: int) -> list[Inst]:
        """Spot instruments by 30-day median volume, as known at the close of the latest month start <= i.

        Coins that stopped trading since the refresh are left out; nothing newer is let in.
        """
        first = self.index.get(self.days[i][:8] + "01", 0)
        if first not in self._ranked:
            pool = [x for x in self.spot if x.has(first) and first - x.start + 1 >= MIN_HISTORY]
            self._ranked[first] = sorted(pool, key=lambda x: (-x.median_volume(first), x.symbol))
        return [x for x in self._ranked[first] if x.has(i)]

    def macro_at(self, series: str, i: int) -> list[float]:
        """Every value of a macro series dated on or before day i."""
        idx, vals = self.macro[series]
        return vals[: bisect_right(idx, i)]


def runs_of(rows: Sequence[tuple], market: str, index: Mapping[str, int]) -> list[Inst]:
    """Cut (symbol, day, close, volume) rows, sorted by symbol and day, into unbroken runs."""
    out: list[Inst] = []
    for sym, day, close, vol in rows:
        i = index.get(day)
        if i is None:
            continue
        if not out or out[-1].symbol != sym or out[-1].end != i - 1:
            out.append(Inst(market, sym, i))
        out[-1].close.append(close)
        out[-1].volume.append(vol)
    return out


def load(db_path: str | Path, end: str) -> Market:
    """Everything the desk knows up to and including day ``end``."""
    db = sqlite3.connect(f"file:{Path(db_path).expanduser()}?mode=ro", uri=True)
    n = (dt.date.fromisoformat(end) - dt.date.fromisoformat(EPOCH)).days + 1
    days = [(dt.date.fromisoformat(EPOCH) + dt.timedelta(days=i)).isoformat() for i in range(n)]
    index = {d: i for i, d in enumerate(days)}
    digest = hashlib.sha256()
    insts = {}
    for m in ("spot", "perp"):
        rows = db.execute(
            "SELECT symbol, day, close, quote_volume FROM bars WHERE market=? AND day<=? ORDER BY symbol, day", (m, end)
        ).fetchall()
        for r in rows:
            digest.update(repr((m, *r)).encode())
        insts[m] = runs_of(rows, m, index)
    funding: dict[str, dict[int, float]] = {}
    partial: dict[str, set[int]] = {}
    for *r, n in db.execute("SELECT symbol, day, rate, n FROM funding WHERE day<=? ORDER BY symbol, day", (end,)):
        # An unfinished day is marked, because a rule may skip it; complete data hashes as it always did.
        digest.update(repr(tuple(r) if n >= SETTLEMENTS else (*r, "partial")).encode())
        funding.setdefault(r[0], {})[index[r[1]]] = r[2]
        if n < SETTLEMENTS:
            partial.setdefault(r[0], set()).add(index[r[1]])
    macro: dict[str, tuple[list[int], list[float]]] = {}
    base = dt.date.fromisoformat(EPOCH)
    for s, d, v in db.execute("SELECT series, day, value FROM macro WHERE day<=? ORDER BY series, day", (end,)):
        digest.update(repr((s, d, v)).encode())
        idx, vals = macro.setdefault(s, ([], []))
        idx.append((dt.date.fromisoformat(d) - base).days)
        vals.append(v)
    db.close()
    return Market(days, insts["spot"], insts["perp"], funding, macro, digest.hexdigest(), partial)


def slippage(inst: Inst, i: int) -> float:
    v = inst.median_volume(i)
    return 0.0005 if v > 100e6 else 0.0010 if v > 20e6 else MAX_SLIPPAGE


# A rule maps (market, day) to the wanted weights, or None for "leave the book alone today".
# Weights are keyed by the instrument's position in the list of all instruments.
Weights = list[tuple[Inst, float]]
Rule = Callable[[Market, int], Weights | None]


def lone_legs(targets: Mapping[tuple, float], has: Callable[[tuple], bool]) -> set[tuple]:
    """Legs whose hedge has no price today: they are not held alone.

    The hedge of a leg is the opposite position in the same coin on the other market (carry). A perpetual without
    one is hedged by the opposite perpetuals of the book (pair trade). A leg that disappears between two trades is found
    at that day's close, so its partner stays open until the next one, in the engine, the ledger and in real life.
    """
    out = set()
    for (market, symbol), w in targets.items():
        if not w or has((market, symbol)):
            continue
        against = [k for k, v in targets.items() if v * w < 0]
        same = {k for k in against if k[1] == symbol}
        out |= same or ({k for k in against if k[0] == "perp"} if market == "perp" else set())
    return out


def simulate(
    m: Market, rule: Rule, start: str, end: str, lag: int = 1, cost_mult: float = 1.0, net_sizing=False
) -> dict:
    """Run a rule over the days (start, end]; returns daily net returns and where they came from.

    ``net_sizing`` sizes the new positions on what is left after cost, as the paper broker does. The registered rounds
    leave it off and charge the cost of the full trade, which is a little too much.
    """
    a, b = m.index[start], m.index[end]
    held: dict[int, tuple[Inst, float]] = {}
    pending: dict[int, Weights | None] = {}
    rets, exposure, turnover = [], [], 0.0
    parts = dict.fromkeys(("price", "funding", "fee", "slippage", "delisting"), 0.0)
    # Signals are read from ``lag`` days before the first trade, so day one already holds a position.
    for t in range(a - lag, a):
        pending[t + lag] = rule(m, t)
    owed = 0.0

    def trade(i: int) -> float:
        """Move the book to the target due at close i; returns the cost as a fraction of equity."""
        nonlocal held, turnover
        want = pending.pop(i, None)
        if want is None:
            return 0.0
        priced = {(x.market, x.symbol): x.has(i) for x, _ in want}
        alone = lone_legs({(x.market, x.symbol): w for x, w in want}, priced.__getitem__)
        new = {id(x): (x, w) for x, w in want if x.has(i) and w and (x.market, x.symbol) not in alone}
        cost, keep = 0.0, 1.0
        legs = [
            (new.get(k, (None, 0.0))[1], held.get(k, (None, 0.0))[1], (new.get(k) or held[k])[0])
            for k in new.keys() | held.keys()
        ]
        legs = [leg for leg in legs if leg[2].has(i)]  # one that ended yesterday was settled as a delisting
        for _ in range(50 if net_sizing else 0):
            keep = 1.0 - sum(abs(w * keep - h) * (FEE[x.market] + slippage(x, i)) * cost_mult for w, h, x in legs)
        for w, h, x in legs:
            size = abs(w * keep - h)
            fee, slip = size * FEE[x.market] * cost_mult, size * slippage(x, i) * cost_mult
            parts["fee"] -= fee
            parts["slippage"] -= slip
            turnover += size
            cost += fee + slip
        held = new
        return cost

    owed = trade(a)
    pending[a + lag] = rule(m, a)
    for i in range(a + 1, b + 1):
        gross = 0.0
        moved = {}
        for k, (x, w) in held.items():
            if x.has(i):
                r = x.px(i) / x.px(i - 1) - 1.0
                f = -m.funding.get(x.symbol, {}).get(i, 0.0) if x.market == "perp" else 0.0
                parts["price"] += w * r
                parts["funding"] += w * f
                gross += w * (r + f)
                moved[k] = (x, w * (1.0 + r))
            else:
                parts["delisting"] -= abs(w) * DELIST_HAIRCUT
                gross -= abs(w) * DELIST_HAIRCUT
        exposure.append(sum(abs(w) for _, w in held.values()))
        growth = 1.0 + gross
        if growth <= 0:  # the book is gone
            rets += [-1.0] + [0.0] * (b - i)
            exposure += [0.0] * (b - i)
            break
        held = {k: (x, w / growth) for k, (x, w) in moved.items()}
        cost = trade(i)
        rets.append((1.0 - owed) * growth * (1.0 - cost) - 1.0)
        owed = 0.0
        pending[i + lag] = rule(m, i)
    return {
        "days": m.days[a + 1 : b + 1],
        "returns": rets,
        "exposure": sum(exposure) / len(exposure),
        "turnover_per_year": turnover / len(rets) * 365,
        "parts": parts,
        "held": [(x.market, x.symbol, w) for x, w in held.values()],
        "wanted": [(x.market, x.symbol, w) for x, w in (pending.get(b + lag) or [])],
    }


def tbill(m: Market, start: str, end: str) -> dict:
    """The 3-month bill held over the same days: the last published yield, divided over 365 days."""
    a, b = m.index[start], m.index[end]
    rets = [m.macro_at("TBILL3M", i - 1)[-1] / 100 / 365 for i in range(a + 1, b + 1)]
    return {"days": m.days[a + 1 : b + 1], "returns": rets, "exposure": 0.0, "turnover_per_year": 0.0}
