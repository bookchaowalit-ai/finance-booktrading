"""Independent check of L01 (n 12), L04 (k 12) and L05 (k 6): own parser and arithmetic in pandas, then the difference
to the engine in every month. Not part of CI: it needs numpy, pandas and the downloaded files.

    python3 tests/recompute.py      # after lr_data.py
"""

import io
import itertools
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

import lr_data  # noqa: E402
import lr_engine  # noqa: E402

VINTAGE = lr_data.vintages(lr_data.STORE.expanduser())[-1]
END = "2026-10"


def table(name: str) -> pd.DataFrame:
    """First table of a French file."""
    z = zipfile.ZipFile(VINTAGE / f"{name}.zip")
    lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
    first = next(k for k, line in enumerate(lines) if line.strip().startswith(","))
    last = first + 1
    while last < len(lines) and lines[last][:6].strip().isdigit():
        last += 1
    got = pd.read_csv(io.StringIO("\n".join(lines[first:last])), index_col=0)
    got.columns = [c.strip() for c in got.columns]
    got.index = pd.PeriodIndex([f"{str(x)[:4]}-{str(x)[4:6]}" for x in got.index], freq="M")
    return got / 100


def bond_returns() -> pd.Series:
    raw = pd.read_csv(VINTAGE / "h15.csv", skiprows=5, index_col=0)
    column = next(c for c in raw.columns if c.startswith("RIFLGFCY10_N"))
    y = pd.to_numeric(raw[column], errors="coerce").dropna() / 100
    y.index = pd.to_datetime(y.index)
    y = y.groupby(y.index.to_period("M")).last()
    when = np.arange(20) + 5 / 6

    def one(old: float, new: float) -> float:
        d = 1 + new / 2
        return (old / 2 / d**when).sum() + d ** -(19 + 5 / 6) - 1

    return pd.Series([np.nan, *(one(a, b) for a, b in itertools.pairwise(y))], index=y.index)


factors, industries, foreign, bond = table("factors"), table("industries"), table("devx"), bond_returns()
bill = factors["RF"]
market = factors["Mkt-RF"] + bill
foreign = (foreign["Mkt-RF"] + foreign["RF"]).reindex(market.index)
year = market.index.year
cost = pd.Series(np.select([year < 1976, year < 1991, year < 2001], [0.01, 0.006, 0.0035], 0.001), index=market.index)


def book(weights: pd.DataFrame, returns: pd.DataFrame, fee, start: str) -> np.ndarray:
    w = weights.shift(1).loc[start:END].fillna(0)
    r = (returns - fee / 12).loc[start:END].fillna(0)
    gross = (w * r).sum(axis=1) + (1 - w.sum(axis=1)) * bill.loc[start:END]
    before = (w * (1 + r)).div(1 + gross, axis=0).shift(1).fillna(0)
    return ((1 - (w - before).abs().sum(axis=1) * cost.loc[start:END]) * (1 + gross) - 1).to_numpy()


def growth(x, k: int):
    return np.log1p(x).rolling(k).sum()


index = (1 + market).cumprod()
trend = (index > index.rolling(12).mean()).astype(float).to_frame("MKT")
leaders = growth(industries, 12).rank(axis=1, ascending=False, method="first").le(6) / 6.0
us, abroad, cash = growth(market, 6), growth(foreign, 6), growth(bill, 6)
dual = pd.DataFrame(
    {"MKT": (us > cash) & (us >= abroad), "DEVX": (us > cash) & (us < abroad), "BOND": us <= cash}
).astype(float)
assets = pd.DataFrame({"MKT": market, "DEVX": foreign, "BOND": bond})

checks = {
    "L01": (book(trend, market.to_frame("MKT"), 0.0005, "1928-01"), "sma", {"n": 12}, "1928-01"),
    "L04": (book(leaders, industries, 0.004, "1928-01"), "indmom", {"k": 12}, "1928-01"),
    "L05": (
        book(dual, assets, pd.Series({"MKT": 0.0005, "DEVX": 0.001, "BOND": 0.001}), "1991-07"),
        "dual",
        {"k": 6},
        "1991-07",
    ),
}
world = lr_data.load(VINTAGE)
world = world.cut(world.index[END])
for name, (own, key, variant, start) in checks.items():
    engine = lr_engine.run(world, key, variant, world.index[start], len(world.months) - 1)["returns"]
    print(f"{name}: {len(own)} months, largest difference {np.abs(own - np.array(engine)).max():.1e}")
