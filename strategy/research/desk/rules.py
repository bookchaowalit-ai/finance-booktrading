"""The registered strategies as rules for ``engine.simulate``. One function per row of ``strategies.json``.

Every rule reads data up to the close of day ``t`` only; ``tests/desk_test.py`` proves it by cutting the
data after ``t`` and asking again. Research only, not investment advice.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from itertools import pairwise

from engine import Market, Rule, Weights

CARRY_CAPITAL = 1.5

# First day of each family's record: the first year in which its inputs exist for a whole year before or
# from its start (perpetual data begins in September 2019, S05 needs a further year of funding history).
STARTS = {"S04": "2020-01-01", "S07": "2020-01-01", "S05": "2021-01-01", "S11": "2020-01-01"}
DEFAULT_START = "2018-01-01"


def trend(n: int, top: int) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        coins = m.ranked(t)[:top]
        out = []
        for x in coins:
            c = x.closes(t, n)
            if c and c[-1] > sum(c) / n:
                out.append((x, 1 / len(coins)))
        return out

    return rule


def hold_universe(top: int) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        coins = m.ranked(t)[:top]
        return [(x, 1 / len(coins)) for x in coins]

    return rule


def _every(m: Market, t: int, days: int) -> bool:
    """True on every ``days``-th calendar day, counted from a fixed date so that all runs agree."""
    return (dt.date.fromisoformat(m.days[t]) - dt.date(2018, 1, 1)).days % days == 0


def best_fifth(score, look: int, top: int, every: int) -> Rule:
    """Equal weight in the fifth of the top coins with the highest score of their last ``look`` + 1 closes."""

    def rule(m: Market, t: int) -> Weights | None:
        if every > 1 and not _every(m, t, every) and not getattr(rule, "fresh", True):
            return None
        rule.fresh = False
        scored = [(score(c), x.symbol, x) for x in m.ranked(t)[:top] if (c := x.closes(t, look + 1))]
        scored.sort(key=lambda s: (-s[0], s[1]))
        pick = scored[: max(1, len(scored) // 5)] if scored else []
        return [(x, 1 / len(pick)) for _, _, x in pick]

    return rule


def xs_momentum(look: int, top: int) -> Rule:
    return best_fifth(lambda c: c[-1] / c[0], look, top, 7)


def xs_reversal(look: int, top: int) -> Rule:
    return best_fifth(lambda c: -c[-1] / c[0], look, top, 1)


def _volatility(c) -> float:
    return statistics.stdev(math.log(b / a) for a, b in pairwise(c))


def low_vol(n: int, top: int) -> Rule:
    return best_fifth(lambda c: -_volatility(c), n, top, 30)


def mean_funding(m: Market, symbol: str, t: int, n: int = 7) -> float | None:
    f = m.funding.get(symbol, {})
    vals = [f[i] for i in range(t - n + 1, t + 1) if i in f]
    return sum(vals) / n if len(vals) == n else None


def funding_carry(hurdle: float, top: int) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        out, seen = [], 0
        for x in m.ranked(t):
            p = m.find("perp", x.symbol, t)
            f = mean_funding(m, x.symbol, t) if p else None
            if f is None:
                continue
            seen += 1
            if f * 365 > hurdle:
                w = 1 / top / CARRY_CAPITAL
                out += [(x, w), (p, -w)]
            if seen == top:
                break
        return out

    return rule


def funding_contrarian(q: float) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        out = []
        for s in ("BTCUSDT", "ETHUSDT"):
            hist = sorted(f for i in range(t - 364, t + 1) if (f := mean_funding(m, s, i)) is not None)
            now, x = mean_funding(m, s, t), m.find("spot", s, t)
            if x and now is not None and len(hist) >= 300 and now < hist[int(q * (len(hist) - 1))]:
                out.append((x, 0.5))
        return out

    return rule


def vol_managed(n: int, target: float) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        x = m.find("spot", "BTCUSDT", t)
        c = x.closes(t, n + 1) if x else None
        if not c:
            return []
        vol = statistics.stdev(math.log(b / a) for a, b in pairwise(c)) * math.sqrt(365)
        return [(x, min(1.0, target / vol) if vol > 0 else 1.0)]

    return rule


def pair_btc_eth(n: int, enter: float = 2.0) -> Rule:
    side = 0

    def rule(m: Market, t: int) -> Weights | None:
        nonlocal side
        b, e = m.find("perp", "BTCUSDT", t), m.find("perp", "ETHUSDT", t)
        cb, ce = (b.closes(t, n), e.closes(t, n)) if b and e else (None, None)
        if not cb or not ce:
            side = 0
            return []
        x = [math.log(i / j) for i, j in zip(cb, ce, strict=True)]
        sd = statistics.stdev(x)
        z = (x[-1] - sum(x) / n) / sd if sd > 0 else 0.0
        before = side
        if side and z * side >= 0:  # long the ratio waits for z to rise to 0, short for it to fall
            side = 0
        if not side and abs(z) > enter:
            side = -1 if z > 0 else 1
        if side == before:
            return None  # do not pay to reset the legs every day
        return [(b, 0.5 * side), (e, -0.5 * side)] if side else []

    return rule


def macro_filter(series: str, n: int = 50, delay: int = 7) -> Rule:
    base = trend(50, 10)

    def rule(m: Market, t: int) -> Weights:
        v = m.macro_at(series, t - delay)[-n:]
        return base(m, t) if len(v) == n and v[-1] < sum(v) / n else []

    return rule


def calendar(k: int) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        # A target read at t earns on day t + 2; the calendar is known in advance.
        d = dt.date.fromisoformat(m.days[t]) + dt.timedelta(days=2)
        near = d.day <= k or (d + dt.timedelta(days=k)).month != d.month
        x = m.find("spot", "BTCUSDT", t)
        return [(x, 1.0)] if near and x else []

    return rule


def carry_band(n: int, enter: float, leave: float, reset: float) -> Rule:
    """Carry in BTC and ETH that opens above ``enter`` a year, closes below ``leave`` and trades little in between."""
    held: dict[str, float] = {}  # symbol -> spot close when the legs were last set

    def rule(m: Market, t: int) -> Weights | None:
        nonlocal held
        now = {}
        for s in ("BTCUSDT", "ETHUSDT"):
            x, p = m.find("spot", s, t), m.find("perp", s, t)
            if not x or not p:
                continue
            # None, an incomplete history, opens nothing and closes nothing.
            f = None if any(i > t - n for i in m.partial.get(s, ()) if i <= t) else mean_funding(m, s, t, n)
            if (f is None or f * 365 >= leave) if s in held else (f is not None and f * 365 > enter):
                now[s] = (x, p)
        if now.keys() == held.keys() and all(abs(x.px(t) / held[s] - 1) < reset for s, (x, _) in now.items()):
            return None  # let the weights drift
        held = {s: x.px(t) for s, (x, _) in now.items()}
        w = 1 / 2 / CARRY_CAPITAL
        return [leg for x, p in now.values() for leg in ((x, w), (p, -w))]

    def follow(m: Market, t: int, target: list) -> None:
        """Take over the position a paper book recorded at day t, whatever today's data says about that day."""
        nonlocal held
        found = {s: m.find("spot", s, t) for market, s, _ in target if market == "spot"}
        held = {s: x.px(t) if x else math.nan for s, x in found.items()}  # no price any more: set the legs again

    rule.follow = follow
    return rule


def calm_trend(n: int, top: int, calm: int, pool: int) -> Rule:
    """The trend rule on the ``top`` calmest of the ``pool`` largest coins, selected every 30 days."""

    def rule(m: Market, t: int) -> Weights:
        s = t - (dt.date.fromisoformat(m.days[t]) - dt.date(2018, 1, 1)).days % 30  # day of the last selection
        if s < 0:
            return []
        scored = [(_volatility(c), x.symbol, x) for x in m.ranked(s)[:pool] if (c := x.closes(s, calm + 1))]
        scored.sort(key=lambda v: v[:2])
        pick = [x for _, _, x in scored[:top]]
        return [(x, 1 / len(pick)) for x in pick if (c := x.closes(t, n)) and c[-1] > sum(c) / n]

    return rule


def hold(*symbols: str) -> Rule:
    def rule(m: Market, t: int) -> Weights:
        found = [x for s in symbols if (x := m.find("spot", s, t))]
        return [(x, 1 / len(symbols)) for x in found]

    return rule


RULES = {
    "S01": trend,
    "S02": xs_momentum,
    "S03": xs_reversal,
    "S04": funding_carry,
    "S05": funding_contrarian,
    "S06": vol_managed,
    "S07": pair_btc_eth,
    "S08": macro_filter,
    "S09": calendar,
    "S10": low_vol,
    "S11": carry_band,
    "S12": calm_trend,
}


def make(strategy: str, params: dict) -> Rule:
    """A fresh rule: some keep state, so every simulation needs its own."""
    return RULES[strategy](**params)


def benchmark(name: str, params: dict) -> Rule | None:
    """The rule a family is measured against; None for cash and for the Treasury bill."""
    if name == "universe_hold":
        return hold_universe(params["top"])
    if name == "btc_hold":
        return hold("BTCUSDT")
    if name == "btc_eth_hold":
        return hold("BTCUSDT", "ETHUSDT")
    if name.startswith("S01:"):
        return trend(**{k: int(v) for k, v in (p.split("=") for p in name[4:].split(","))})
    if name in ("cash", "tbill"):
        return None
    raise ValueError(f"unknown benchmark {name!r}")
