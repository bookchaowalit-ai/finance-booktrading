"""Forward book of the long-run desk: write down next month's weights before the month starts, score them later.

Simulation only: there is no account, no key and no order here. The journal is append-only and hash-chained, so a
decision cannot be changed or backdated without ``verify`` failing. Scores arrive about two months late, when the
source publishes. Months, weights and returns stay in ``--store``; they are not committed.

    python3 lr_forward.py            # weekly: fetch, check, score, and from the 20th decide the next month
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import lr_data  # noqa: E402
import lr_engine as eng  # noqa: E402
import lr_stats as st  # noqa: E402

DECIDE_FROM_DAY = 20  # late in the month, to use the newest file, but always before the month it is for
DELAY = 3  # the month decided uses data up to three months before it, even when newer data is there
MAX_AGE = 4  # one month more is accepted when the source is late
GENESIS = "0" * 64


# ------------------------------------------------------------------ journal


def digest(prev: str, body: dict) -> str:
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode()).hexdigest()


def read(path: Path) -> list[dict]:
    """All entries, or an error when the chain does not hold or its end is missing.

    ``<journal>.head`` holds the number of entries and the last hash, so a lost tail is noticed. The head is also
    printed in the report, which leaves this machine.
    """
    rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    prev = GENESIS
    for k, r in enumerate(rows):
        body = {a: b for a, b in r.items() if a not in ("prev", "sha")}
        if r["prev"] != prev or r["sha"] != digest(prev, body):
            raise ValueError(f"journal entry {k} was changed")
        prev = r["sha"]
    head = path.with_suffix(".head")
    if head.exists():
        n, sha = head.read_text().split()
        if len(rows) < int(n) or (int(n) and rows[int(n) - 1]["sha"] != sha):
            raise ValueError(f"journal has lost entries: {len(rows)} left, {n} written")
    return rows


def append(path: Path, body: dict) -> dict:
    rows = read(path)
    prev = rows[-1]["sha"] if rows else GENESIS
    row = {**body, "prev": prev, "sha": digest(prev, body)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    path.with_suffix(".head").write_text(f"{len(rows) + 1} {row['sha']}\n")
    return row


# ------------------------------------------------------------------ decide


def next_month(day: dt.date) -> str:
    return f"{day.year + day.month // 12}-{day.month % 12 + 1:02d}"


def months_between(a: str, b: str) -> int:
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:])


def wanted(w: lr_data.World, book: dict, month: str) -> eng.Weights:
    """Weights of ``month`` from the last month in ``w``. Calendar rules look at the month itself."""
    if book["key"] == "tom":
        return {"TOM": 1.0}
    if book["key"] == "halloween":
        return {"MKT": 1.0} if int(month[5:]) in (11, 12, 1, 2, 3, 4) else {}
    return eng.rule_of(book["key"], book["variant"])(w, len(w.months) - 1)


def decide(path: Path, w: lr_data.World, books: list[dict], now: dt.datetime) -> dict | None:
    """Record the weights of the month after ``now``. There is no way to name another month."""
    month = next_month(now.date())
    if now.day < DECIDE_FROM_DAY or any(r["kind"] == "decision" and r["month"] == month for r in read(path)):
        return None
    late = months_between(w.months[-1], month) - DELAY
    if late < 0:
        w = w.cut(len(w.months) - 1 + late)
    if months_between(w.months[-1], month) > MAX_AGE:
        raise ValueError(f"data ends {w.months[-1]}, too old to decide {month}")
    body = {
        "kind": "decision",
        "month": month,
        "made_at": now.isoformat(timespec="seconds"),
        "vintage": w.vintage,
        "data_through": w.months[-1],
        "weights": {b["id"]: wanted(w, b, month) for b in books},
    }
    return append(path, body)


# ------------------------------------------------------------------ score


def scores(w: lr_data.World, decisions: list[dict], books: list[dict]) -> dict:
    """Net returns of every book and its benchmark over the decided months that the source has published.

    A month nobody decided (the job was down) keeps the weights of the month before.
    """
    plan = {d["month"]: d["weights"] for d in decisions}
    first = min(plan, default="9999-99")
    if first not in w.index:
        return {}
    a, z = w.index[first], len(w.months) - 1
    filled, last = {}, plan[first]
    for m in w.months[a:]:
        last = filled[m] = plan.get(m, last)
    out = {}
    for b in books:
        if b["key"] == "tom":
            run = eng.simulate_tom(w, a, z)
        else:
            run = eng.simulate(w, lambda _, i, k=b["id"]: filled[w.months[i + 1]].get(k, {}), a, z)
        bench = eng.simulate(w, eng.benchmark_of(b["benchmark"], w), a, z)
        out[b["id"]] = {"returns": run["returns"], "benchmark": bench["returns"]}
    return {"months": w.months[a:], "bills": w.series["BILL"][a:], "books": out}


def record_scores(path: Path, w: lr_data.World, books: list[dict]) -> list[str]:
    """Write down each newly published month once, with the vintage it was scored on. Later revisions do not change it."""
    entries = read(path)
    s = scores(w, [r for r in entries if r["kind"] == "decision"], books)
    done = {r["month"] for r in entries if r["kind"] == "score"}
    new = [m for m in s.get("months", []) if m not in done]
    for m in new:
        i = s["months"].index(m)
        got = {k: [b["returns"][i], b["benchmark"][i]] for k, b in s["books"].items()}
        append(path, {"kind": "score", "month": m, "vintage": w.vintage, "returns": got})
    return new


def years_to_tell(alpha: float, noise: float, t: float = 2.0) -> float:
    """Years until an edge of ``alpha`` a year, seen through ``noise`` a year, is expected to reach ``t``."""
    return math.inf if alpha <= 0 else (t * noise / alpha) ** 2


def report(w: lr_data.World, entries: list[dict], books: list[dict]) -> str:
    decisions = [r for r in entries if r["kind"] == "decision"]
    last = decisions[-1] if decisions else None
    scored = [r for r in entries if r["kind"] == "score"]
    n = len(scored)
    lines = [
        "# Long-run forward book",
        "",
        "Simulated. No account and no order. A rule in this list is under observation, not recommended.",
        "",
        f"- Data through {w.months[-1]} (vintage {w.vintage})",
        f"- Months decided: {len(decisions)}, scored: {n}"
        + (f" ({scored[0]['month']} to {scored[-1]['month']})" if n else ""),
        f"- Journal: {len(entries)} entries, head `{entries[-1]['sha'] if entries else GENESIS}`",
        "- L10 and L11 follow the published portfolio: the source picks its stocks again each month, so only the weight is",
        "  decided here, not the list of stocks.",
        "- Every line needs years of months before it says anything; see the column on the right.",
        "",
        f"| Book | Verdict of the backtest | Weights for {last['month'] if last else '-'} | Growth, net | Benchmark | Worst fall | Years to tell |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in books:
        want = ", ".join(f"{k} {v:.0%}" for k, v in sorted(last["weights"].get(b["id"], {}).items())) if last else ""
        cells = ["-", "-", "-"]
        if n:
            r, q = ([x["returns"][b["id"]][k] for x in scored] for k in (0, 1))
            fall = st.drawdown(r)[0]
            flag = " (beyond the backtest's 95 % range)" if fall > b["worst_5pct"] else ""
            cells = [
                f"{math.prod(1 + x for x in r) - 1:+.1%}",
                f"{math.prod(1 + x for x in q) - 1:+.1%}",
                f"{fall:.1%}{flag}",
            ]
        years = years_to_tell(b["alpha"], b["noise"])
        tell = "never at this edge" if math.isinf(years) else "over 200" if years > 200 else f"{years:.0f}"
        lines.append(f"| {b['id']} {b['name']} | {b['verdict']} | {want or 'bills'} | {' | '.join(cells)} | {tell} |")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, default=lr_data.STORE)
    p.add_argument("--offline", action="store_true", help="use the newest file already in the store")
    a = p.parse_args(argv)
    store = a.store.expanduser()
    before = lr_data.vintages(store)
    path = before[-1] if a.offline and before else lr_data.fetch(store)
    w = lr_data.load(path)
    bad = [q for q in lr_data.check(w) if q["blocking"] and not q["ok"]]
    if bad:
        print("; ".join(f"{q['check']}: {q['detail']}" for q in bad), file=sys.stderr)
        return 1
    books = json.loads((HERE / "registry/books.json").read_text())["books"]
    journal = store / "forward/journal.jsonl"
    if before and before[-1] != path:
        append(journal, {"kind": "revision", **lr_data.revisions(lr_data.load(before[-1]), w)})
    record_scores(journal, w, books)
    made = decide(journal, w, books, dt.datetime.now(dt.UTC))
    text = report(w, read(journal), books)
    (store / "forward").mkdir(parents=True, exist_ok=True)
    (store / "forward/status.md").write_text(text)
    if made:
        (store / f"forward/{made['month']}.md").write_text(text)
    print(f"{'decided ' + made['month'] if made else 'nothing to decide'}; data through {w.months[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
