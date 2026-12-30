"""Fire drill: run the paper broker through a historic crash and check that its controls work.

    python3 drill.py --db ~/.local/share/quant-desk/market.db --start 2021-11-10 --end 2022-12-31

Every book is run twice over the same days: with its drawdown limit and with none. The drill passes when each
ledger reconciles with the engine, no order is filled after the switch has closed a book, and a second run
changes nothing. It says nothing about future profit.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence

import paper
from engine import Market, load
from round1 import HERE


def drill(m: Market, spec: Mapping) -> dict:
    free = {**spec, "id": spec["id"] + "-free", "max_drawdown": 10.0}
    db, out = paper.connect(":memory:"), {}
    for s in (spec, free):
        paper.advance(db, m, s)
        out[s["id"]] = (paper.summary(db, m, s), paper.reconcile(db, m, s))
    before = [tuple(r) for r in db.execute("SELECT * FROM equity ORDER BY book, day")]
    paper.advance(db, m, spec)
    same = before == [tuple(r) for r in db.execute("SELECT * FROM equity ORDER BY book, day")]
    (kept, rec), (loose, rec_free) = out[spec["id"]], out[free["id"]]
    late = 0
    if kept["killed"]:
        closed = m.days[min(m.index[kept["killed"]] + 1, len(m.days) - 1)]
        late = db.execute("SELECT COUNT(*) FROM fills WHERE book=? AND day>?", (spec["id"], closed)).fetchone()[0]
    return {
        "book": spec["id"],
        "killed": kept["killed"],
        "with_switch": {"net": kept["net_return"], "max_dd": kept["max_drawdown"]},
        "without_switch": {"net": loose["net_return"], "max_dd": loose["max_drawdown"]},
        "replay_gap": rec_free["replay_gap"],
        "orders": kept["orders"],
        "ok": rec["ok"] and rec_free["ok"] and same and not late and not (kept["killed"] and kept["positions"]),
        "problems": rec["problems"] + rec_free["problems"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Crash drill of the paper broker (simulation only).")
    ap.add_argument("--db", required=True)
    ap.add_argument("--start", default="2021-11-10")
    ap.add_argument("--end", default="2022-12-31")
    ap.add_argument("--json", help="write the result to this file")
    args = ap.parse_args(argv)
    m = load(args.db, args.end)
    rows = [drill(m, {**s, "start": args.start}) for s in paper.load_books(HERE / "registry/books.json")]
    for r in rows:
        w, f = r["with_switch"], r["without_switch"]
        print(
            f"{r['book']}  switch {r['killed'] or 'not hit':10}  max drawdown {w['max_dd']:6.1%} (without {f['max_dd']:6.1%})  "
            f"net {w['net']:7.1%} (without {f['net']:7.1%})  replay gap {r['replay_gap']:+.5%}  {'ok' if r['ok'] else r['problems'] or 'FAIL'}"
        )
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"start": args.start, "end": args.end, "books": rows}, fh, indent=1)
            fh.write("\n")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
