"""Which one-day value-at-risk model holds up on the US market since 1930? See registry/PREREGISTRATION.md.

python3 lr_risk.py --out <dir>
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from bisect import bisect_left, insort
from collections import deque
from collections.abc import Iterator, Sequence
from pathlib import Path
from statistics import NormalDist

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import lr_data  # noqa: E402
import lr_stats as st  # noqa: E402
from models import cornish_fisher_var  # noqa: E402

MODELS = ("hs500", "ewma_n", "ewma_cf", "fhs")
LEVELS = (0.95, 0.99)
WINDOW, DECAY = 500, 0.94
CRISES = {
    "1929-32": ("1929-01", "1932-12"),
    "1987": ("1987-01", "1987-12"),
    "2008-09": ("2008-01", "2009-12"),
    "2020": ("2020-01", "2020-12"),
}


class Rolling:
    """The last ``WINDOW`` values, sorted, with their power sums."""

    def __init__(self, values: Sequence[float]) -> None:
        self.queue = deque(values)
        self.sorted = sorted(values)

    def push(self, x: float) -> None:
        old = self.queue.popleft()
        del self.sorted[bisect_left(self.sorted, old)]
        self.queue.append(x)
        insort(self.sorted, x)

    def quantile(self, p: float) -> float:
        at = p * (len(self.sorted) - 1)
        k = int(at)
        return self.sorted[k] + (at - k) * (self.sorted[k + 1] - self.sorted[k])

    def shape(self) -> tuple[float, float]:
        """Skewness and excess kurtosis."""
        x = self.queue
        n = len(x)
        m = math.fsum(x) / n
        d2 = [(v - m) ** 2 for v in x]
        var = math.fsum(d2) / n
        skew = math.fsum(a * (v - m) for a, v in zip(d2, x, strict=True)) / n / var**1.5
        return skew, math.fsum(a * a for a in d2) / n / var**2 - 3.0


def forecasts(returns: Sequence[float]) -> Iterator[dict]:
    """One dict per day from day ``WINDOW`` on, {(model, level): VaR as a positive number}, made before that day."""
    first = returns[:WINDOW]
    var = math.fsum(r * r for r in first) / WINDOW
    raw = Rolling(first)
    shocks = Rolling([r / math.sqrt(var) for r in first])
    z = {q: NormalDist().inv_cdf(1 - q) for q in LEVELS}
    for r in returns[WINDOW:]:
        sd = math.sqrt(var)
        skew, kurt = shocks.shape()
        out = {}
        for q in LEVELS:
            out["hs500", q] = -raw.quantile(1 - q)
            out["ewma_n", q] = -z[q] * sd
            out["ewma_cf", q] = cornish_fisher_var(0.0, sd, skew, kurt, q)
            out["fhs", q] = -shocks.quantile(1 - q) * sd
        yield out
        raw.push(r)
        shocks.push(r / sd)
        var = DECAY * var + (1 - DECAY) * r * r


def validate(w: lr_data.World, start: str = "1930-01") -> dict:
    days = [(m, r) for m, d in zip(w.months, w.days, strict=True) for r, _ in d]
    every = [(m, r, f) for (m, r), f in zip(days[WINDOW:], forecasts([r for _, r in days]), strict=True)]
    rows = [x for x in every if x[0] >= start]
    out = []
    for name in MODELS:
        for q in LEVELS:
            hits = [r < -f[name, q] for _, r, f in rows]
            n, k = len(hits), sum(hits)
            crisis = {}
            for c, (a, b) in CRISES.items():
                part = [r < -f[name, q] for m, r, f in every if a <= m <= b]
                crisis[c] = {"days": len(part), "breaches": sum(part), "expected": len(part) * (1 - q)}
            out.append(
                {
                    "model": name,
                    "level": q,
                    "days": n,
                    "breach_rate": k / n,
                    "expected_rate": 1 - q,
                    "kupiec_p": st.kupiec(k, n, 1 - q),
                    "christoffersen_p": st.christoffersen(hits),
                    "quantile_loss": math.fsum(st.quantile_loss(r, f[name, q], 1 - q) for _, r, f in rows) / n,
                    "breach_after_breach": sum(a and b for a, b in itertools.pairwise(hits)) / max(k, 1),
                    "crises": crisis,
                }
            )
    winner = min((r for r in out if r["level"] == 0.99), key=lambda r: r["quantile_loss"])["model"]
    return {"from": rows[0][0], "to": rows[-1][0], "winner": winner, "models": out}


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, default=lr_data.STORE)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    end = json.loads((HERE / "registry/strategies.json").read_text())["data_end"]
    w = lr_data.load(lr_data.vintages(a.store.expanduser())[-1])
    report = validate(w.cut(w.index[end]))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "risk.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"lowest quantile loss at 99 %: {report['winner']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
