"""Features, the eleven registered rules, and the monthly simulator with costs. See registry/PREREGISTRATION.md.

A rule maps (world, i) to the wanted weights of risky assets, reading nothing after month ``i``. What is not placed
sits in Treasury bills. Weights for month t come from month t-1, or t-1-lag. No shorts, no leverage.
"""

from __future__ import annotations

import math
import statistics
from bisect import insort
from collections.abc import Callable

from lr_data import World

Weights = dict[str, float]
Rule = Callable[[World, int], Weights]
FEE = {"MKT": 0.0005, "DEVX": 0.0010, "EM": 0.0010, "BOND": 0.0010, "IND": 0.0040, "STYLE": 0.0030}
TURNOVER = {"VALUE": 0.0291, "LOWVAR": 0.246, "MOM": 0.345}  # share of the portfolio replaced each month


# ------------------------------------------------------------------ features (each value uses months <= i only)


def _memo(w: World, key: tuple, make: Callable[[], list]) -> list:
    store = w.__dict__.setdefault("_memo", {})
    if key not in store:
        store[key] = make()
    return store[key]


def level(w: World, name: str) -> list[float | None]:
    """Total-return index: product of (1 + r) from the first month of the series."""

    def make() -> list[float | None]:
        out, x = [], 1.0
        for r in w.series[name]:
            if r is not None:
                x *= 1.0 + r
            out.append(None if r is None else x)
        return out

    return _memo(w, ("level", name), make)


def growth(w: World, name: str, i: int, k: int) -> float | None:
    """Growth factor over the k months ending at i; None when the series is shorter."""
    if i - k + 1 < 0 or w.series[name][i - k + 1] is None or w.series[name][i] is None:
        return None
    lv = level(w, name)
    before = lv[i - k] if i >= k else None
    return lv[i] / (1.0 if before is None else before)


def above_average(w: World, name: str, i: int, n: int) -> bool | None:
    """Is the index above the mean of its last n month-end values, the latest one included?"""
    if i - n + 1 < 0:
        return None
    window = level(w, name)[i - n + 1 : i + 1]
    return None if window[0] is None or window[-1] is None else window[-1] > sum(window) / n


def realised_vol(w: World) -> list[float]:
    """Square root of the summed squared daily market returns of each month."""
    return _memo(w, ("rv",), lambda: [math.sqrt(sum(a * a for a, _ in d)) for d in w.days])


def median_so_far(w: World) -> list[float]:
    """Median of the realised volatility of all months up to and including each month."""

    def make() -> list[float]:
        seen: list[float] = []
        out = []
        for v in realised_vol(w):
            insort(seen, v)
            out.append(statistics.median(seen) if len(seen) < 3 else _mid(seen))
        return out

    return _memo(w, ("median",), make)


def _mid(s: list[float]) -> float:
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def trailing_vol(w: World, name: str, i: int, n: int) -> float | None:
    x = w.series[name][i - n + 1 : i + 1] if i - n + 1 >= 0 else []
    return statistics.stdev(x) if len(x) == n and None not in x else None


# ------------------------------------------------------------------ rules


def sma(n: int, asset: str = "MKT") -> Rule:
    return lambda w, i: {asset: 1.0} if above_average(w, asset, i, n) else {}


def tsmom(k: int, asset: str = "MKT") -> Rule:
    def rule(w: World, i: int) -> Weights:
        a, b = growth(w, asset, i, k), growth(w, "BILL", i, k)
        return {asset: 1.0} if a is not None and b is not None and a > b else {}

    return rule


def volman(p: int) -> Rule:
    return lambda w, i: {"MKT": min(1.0, (median_so_far(w)[i] / realised_vol(w)[i]) ** p)}


def indmom(k: int, top: int = 6) -> Rule:
    def rule(w: World, i: int) -> Weights:
        got = [(g, name) for name in w.industries if (g := growth(w, name, i, k)) is not None]
        best = sorted(got, key=lambda x: (-x[0], x[1]))[:top]
        return {name: 1.0 / top for _, name in best}

    return rule


def dual(k: int) -> Rule:
    def rule(w: World, i: int) -> Weights:
        us, ex, bill = (growth(w, s, i, k) for s in ("MKT", "DEVX", "BILL"))
        if us is None or ex is None or bill is None:
            return {}
        return {("MKT" if us >= ex else "DEVX") if us > bill else "BOND": 1.0}

    return rule


def invvol(n: int) -> Rule:
    def rule(w: World, i: int) -> Weights:
        a, b = trailing_vol(w, "MKT", i, n), trailing_vol(w, "BOND", i, n)
        if not a or not b:
            return {}
        return {"MKT": b / (a + b), "BOND": a / (a + b)}

    return rule


def halloween() -> Rule:
    # The weight is for month i+1; November to April means i+1 in 11, 12, 1, 2, 3, 4, so i in 10, 11, 12, 1, 2, 3.
    return lambda w, i: {"MKT": 1.0} if int(w.months[i][5:]) in (10, 11, 12, 1, 2, 3) else {}


def always(weights: Weights) -> Rule:
    return lambda w, i: weights


def rule_of(key: str, v: dict) -> Rule:
    made = {
        "sma": lambda: sma(v["n"]),
        "tsmom": lambda: tsmom(v["k"]),
        "volman": lambda: volman(v["p"]),
        "indmom": lambda: indmom(v["k"]),
        "dual": lambda: dual(v["k"]),
        "invvol": lambda: invvol(v["n"]),
        "halloween": halloween,
        "value": lambda: always({f"VALUE_{v['size']}": 1.0}),
        "lowvar": lambda: always({"LOWVAR": 1.0}),
        "mom": lambda: always({f"MOM_{v['size']}": 1.0}),
    }
    return made[key]()


def benchmark_of(name: str, w: World) -> Rule:
    if name == "IND_EW":
        return always({k: 1.0 / len(w.industries) for k in w.industries})
    return always(
        {"MKT": {"MKT": 1.0}, "MKT_DEVX": {"MKT": 0.5, "DEVX": 0.5}, "SIXTY_FORTY": {"MKT": 0.6, "BOND": 0.4}}[name]
    )


# ------------------------------------------------------------------ simulator


def one_way(month: str) -> float:
    y = int(month[:4])
    return 0.0100 if y < 1976 else 0.0060 if y <= 1990 else 0.0035 if y <= 2000 else 0.0010


def kind(asset: str) -> str:
    return "IND" if asset.startswith("IND_") else asset if asset in FEE else "STYLE"


def simulate(
    w: World, rule: Rule, start: int, end: int, lag: int = 0, cost_mult: float = 1.0, held: Weights | None = None
) -> dict:
    """Months start..end inclusive. The book begins with ``held`` (bills if none) and pays for its first purchase."""
    held = held or {}
    rets, exposure, turnover, costs = [], 0.0, 0.0, 0.0
    for t in range(start, end + 1):
        want = rule(w, t - 1 - lag)
        rate = one_way(w.months[t]) * cost_mult
        paid = 0.0
        for a in sorted(want.keys() | held.keys()):  # a fixed order, so that a run repeats to the last digit
            size = abs(want.get(a, 0.0) - held.get(a, 0.0))
            inside = 2.0 * TURNOVER.get(a.split("_")[0], 0.0) * want.get(a, 0.0)
            traded = size + inside
            turnover += traded
            paid += traded * rate * (2.0 if a.endswith("_small") else 1.0)
        bill = w.series["BILL"][t]
        gross = (1.0 - sum(want.values())) * bill
        after = {}
        for a, x in want.items():
            r = w.series[a][t]
            if r is None:
                raise ValueError(f"{a} has no return in {w.months[t]}")
            r -= FEE[kind(a)] / 12.0 * cost_mult
            gross += x * r
            after[a] = x * (1.0 + r)
        held = {a: v / (1.0 + gross) for a, v in after.items()}
        exposure += sum(want.values())
        costs += paid
        rets.append((1.0 - paid) * (1.0 + gross) - 1.0)
    n = len(rets)
    return {
        "returns": rets,
        "exposure": exposure / n,
        "turnover": turnover / n * 12,
        "cost": costs / n * 12,
        "held": held,
    }


def simulate_tom(
    w: World, start: int, end: int, lag: int = 0, cost_mult: float = 1.0, held: Weights | None = None
) -> dict:
    """Turn of the month: in the market on the last trading day and the first three. ``lag`` shifts it by whole days.

    The exchange calendar is published in advance, so knowing which day is the last one is not a look into the future.
    """
    rets, share, costs, trades, inside = [], 0.0, 0.0, 0, bool(held)
    for t in range(start, end + 1):
        days = w.days[t]
        n = len(days)
        held = {(j + lag) % n for j in (-1, 0, 1, 2)}
        x, count = 1.0, 0
        for j, (mkt, bill) in enumerate(days):
            count += (j in held) != inside
            inside = j in held
            x *= 1.0 + (mkt if inside else bill)
        paid = count * one_way(w.months[t]) * cost_mult
        trades += count
        share += len(held) / n
        costs += paid
        rets.append(x * (1.0 - paid) * (1.0 - FEE["MKT"] / 12 * cost_mult * len(held) / n) - 1.0)
    m = len(rets)
    return {
        "returns": rets,
        "exposure": share / m,
        "turnover": trades / m * 12,
        "cost": costs / m * 12,
        "held": {"TOM": 1.0} if inside else {},
    }


def run(w: World, key: str, variant: dict, start: int, end: int, lag: int = 0, cost_mult: float = 1.0) -> dict:
    if key == "tom":
        return simulate_tom(w, start, end, lag, cost_mult)
    return simulate(w, rule_of(key, variant), start, end, lag, cost_mult)
