"""How far can the gate be trusted? Run it where the answer is known.

Null worlds: months shuffled inside three spans, days shuffled inside months, industries given one mean, style
portfolios stripped of their alpha. No rule has an edge there, so every pass is a false one. Then a known edge is
added to every strategy to see how much of it the gate can find.

    python3 lr_calibrate.py --out <dir> --worlds 200 --jobs 4
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from collections.abc import Sequence
from multiprocessing import get_context
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import lr_data  # noqa: E402
import lr_round as rnd  # noqa: E402
import lr_stats as st  # noqa: E402

EDGES = (0.0, 0.01, 0.02, 0.03, 0.04)
SPANS = ("1962-02", "1990-07")
_base: lr_data.World | None = None


def neutral(w: lr_data.World) -> lr_data.World:
    """Same volatility and correlation, but no industry and no style is better than another."""
    s = dict(w.series)
    means = {k: sum(v for v in s[k] if v is not None) / sum(v is not None for v in s[k]) for k in w.industries}
    middle = sum(means.values()) / len(means)
    for k, m in means.items():
        s[k] = [None if v is None else v - m + middle for v in s[k]]
    for k in lr_data.STYLE:
        rows = [(v, m, b) for v, m, b in zip(s[k], s["MKT"], s["BILL"], strict=True) if v is not None]
        a = st.alpha([v - b for v, _, b in rows], [m - b for _, m, b in rows])["alpha"] / 12
        # Months before the series starts are filled with the market, so that shuffling leaves no hole.
        s[k] = [m if v is None else v - a for v, m in zip(s[k], s["MKT"], strict=True)]
    return lr_data.World(w.months, s, w.days)


def shuffled(w: lr_data.World, seed: int) -> lr_data.World:
    """Move whole months, so everything that happened in the same month stays together."""
    rng = random.Random(seed)
    cuts = [0, *(w.index[m] for m in SPANS), len(w.months)]
    order: list[int] = []
    for a, b in itertools.pairwise(cuts):
        part = list(range(a, b))
        rng.shuffle(part)
        order += part
    days = [rng.sample(w.days[j], len(w.days[j])) for j in order]
    keep = {k: [v[j] for j in order] for k, v in w.series.items() if k != "EM"}
    return lr_data.World(w.months, keep, days)


def _start(path: str, end: str) -> None:
    global _base
    w = lr_data.load(Path(path))
    _base = neutral(w.cut(w.index[end]))


def _world(seed: int) -> dict:
    w = shuffled(_base, seed)
    out = {}
    for s in rnd.REGISTRY["strategies"]:
        cache: dict = {}
        out[s["id"]] = [rnd.judge(rnd.trial(w, s, e, cache))["failed"] for e in EDGES]
    return out


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, default=lr_data.STORE)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--worlds", type=int, default=200)
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args(argv)
    path = a.store.expanduser() / "vintages" / lr_data.newest(a.store).vintage
    with get_context("spawn").Pool(a.jobs, _start, (str(path), rnd.REGISTRY["data_end"])) as pool:
        worlds = pool.map(_world, range(a.worlds), chunksize=5)
    ids = [s["id"] for s in rnd.REGISTRY["strategies"]]
    n = len(worlds)
    report = {
        "worlds": n,
        "edges": EDGES,
        "pass_rate": {i: [sum(not x[i][e] for x in worlds) / n for e in range(len(EDGES))] for i in ids},
        "any_false_pass": sum(any(not x[i][0] for i in ids) for x in worlds) / n,
        "null_fail_by_point": {k: sum(k in x[i][0] for x in worlds for i in ids) / n / len(ids) for k in rnd.POINTS},
    }
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "calibration.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
