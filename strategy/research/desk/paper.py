"""Paper broker of the quant desk: order lifecycle, ledger, reconciliation and a latched kill switch.

Simulation only. There is no exchange client in this folder and no way to send an order. Each book trades
made-up money on its own, so one failing book never touches another.

Life of an order: ``pending`` (signal at a close) -> ``filled`` (next day's close, slippage and fee charged),
``rejected`` (over a limit, or no price) or ``cancelled`` (the kill switch closed the book).

Kill switch: when a book's drawdown passes its limit the switch latches, open orders are cancelled, also those due at
that very close, and the book is closed at the next close. Nothing in this code can release it. A new trial needs a new book id in
``registry/books.json``, which leaves the old book and its loss on record.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from engine import DELIST_HAIRCUT, FEE, Inst, Market, lone_legs, simulate, slippage, tbill
from rules import benchmark, make

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, book TEXT, signal_day TEXT, due_day TEXT, market TEXT,
    symbol TEXT, target REAL, status TEXT, reason TEXT, UNIQUE (book, due_day, market, symbol));
CREATE TABLE IF NOT EXISTS fills (id INTEGER PRIMARY KEY, order_id INTEGER, book TEXT, day TEXT, market TEXT,
    symbol TEXT, qty REAL, close REAL, price REAL, fee REAL, slippage REAL, kind TEXT);
CREATE TABLE IF NOT EXISTS positions (book TEXT, market TEXT, symbol TEXT, qty REAL, avg REAL, last REAL,
    PRIMARY KEY (book, market, symbol));
CREATE TABLE IF NOT EXISTS equity (book TEXT, day TEXT, equity REAL, cash REAL, realized REAL, unrealized REAL,
    fees REAL, slippage REAL, funding REAL, peak REAL, PRIMARY KEY (book, day));
CREATE TABLE IF NOT EXISTS signals (book TEXT, day TEXT, target TEXT, PRIMARY KEY (book, day));
CREATE TABLE IF NOT EXISTS rates (book TEXT, day TEXT, symbol TEXT, rate REAL, PRIMARY KEY (book, day, symbol));
CREATE TABLE IF NOT EXISTS events (book TEXT, day TEXT, kind TEXT, detail TEXT, UNIQUE (book, day, kind, detail));
"""


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def killed(db: sqlite3.Connection, book: str) -> str | None:
    row = db.execute("SELECT day FROM events WHERE book=? AND kind='kill'", (book,)).fetchone()
    return row["day"] if row else None


class Book:
    """One book's state for one day; every change goes through ``fill`` so the fills explain it all."""

    def __init__(self, db: sqlite3.Connection, spec: Mapping):
        self.db, self.spec, self.id = db, spec, spec["id"]
        last = db.execute("SELECT * FROM equity WHERE book=? ORDER BY day DESC LIMIT 1", (self.id,)).fetchone()
        self.day = last["day"] if last else None
        self.cash = last["cash"] if last else spec["capital"]
        self.sums = {k: last[k] if last else 0.0 for k in ("realized", "fees", "slippage", "funding")}
        self.peak = last["peak"] if last else spec["capital"]
        rows = db.execute("SELECT * FROM positions WHERE book=?", (self.id,))
        self.pos = {(r["market"], r["symbol"]): [r["qty"], r["avg"], r["last"]] for r in rows}

    def value(self) -> float:
        """Cash plus spot at its price plus the open result of the perpetuals."""
        return self.cash + sum(q * (px if k[0] == "spot" else px - avg) for k, (q, avg, px) in self.pos.items())

    def fill(self, order_id: int | None, day: str, key: tuple, qty: float, close: float, slip: float, kind: str):
        price = close * (1 + slip if qty > 0 else 1 - slip)
        fee = 0.0 if kind == "delisted" else abs(qty) * close * FEE[key[0]]
        have, avg, _ = self.pos.get(key, (0.0, 0.0, close))
        closing = min(abs(qty), abs(have)) if have * qty < 0 else 0.0
        gain = closing * (price - avg) * (1 if have > 0 else -1)
        now = have + qty
        if have * now <= 0:  # opened, closed or turned round
            avg = price
        elif abs(now) > abs(have):
            avg = (avg * abs(have) + price * abs(qty)) / abs(now)
        self.cash += (gain if key[0] == "perp" else -qty * price) - fee
        self.sums["realized"] += gain
        self.sums["fees"] += fee
        self.sums["slippage"] += abs(qty) * abs(price - close)
        if abs(now) * close < 1e-9:
            self.pos.pop(key, None)
        else:
            self.pos[key] = [now, avg, close]
        self.db.execute(
            "INSERT INTO fills (order_id, book, day, market, symbol, qty, close, price, fee, slippage, kind) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (order_id, self.id, day, *key, qty, close, price, fee, abs(qty) * abs(price - close), kind),
        )

    def event(self, day: str, kind: str, detail: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO events VALUES (?,?,?,?)", (self.id, day, kind, detail))

    def mark(self, m: Market, i: int) -> None:
        """New prices, funding of the day, and a forced close of whatever stopped trading."""
        for key, (qty, _, last) in list(self.pos.items()):
            x = m.find(*key, i)
            if x is None:
                self.fill(None, m.days[i], key, -qty, last, DELIST_HAIRCUT, "delisted")
                self.event(m.days[i], "delisted", f"{key[0]} {key[1]}")
                continue
            if key[0] == "perp":  # the engine applies the rate to the notional at the previous close
                rate = m.funding.get(key[1], {}).get(i, 0.0)
                self.db.execute("INSERT INTO rates VALUES (?,?,?,?)", (self.id, m.days[i], key[1], rate))
                paid = -qty * last * rate
                self.cash += paid
                self.sums["funding"] += paid
            self.pos[key][2] = x.px(i)

    def execute(self, m: Market, i: int) -> None:
        """Fill the orders due at this close, all sized on the same equity net of their own cost."""
        day = m.days[i]
        due = self.db.execute("SELECT * FROM orders WHERE book=? AND due_day=? AND status='pending'", (self.id, day))
        todo: list[tuple[int, Inst, float]] = []
        orders = due.fetchall()
        found = {(o["market"], o["symbol"]): m.find(o["market"], o["symbol"], i) for o in orders}
        targets = {(o["market"], o["symbol"]): o["target"] for o in orders}
        alone = lone_legs(targets, lambda key: found[key] is not None)
        for o in orders:
            key = (o["market"], o["symbol"])
            x = found[key]
            if x is None or (key in alone and key not in self.pos):
                why = "no price" if x is None else "hedge has no price"
                self.db.execute("UPDATE orders SET status='rejected', reason=? WHERE id=?", (why, o["id"]))
            else:
                todo.append((o["id"], x, 0.0 if key in alone else o["target"]))
        equity = self.value()

        def held(x: Inst) -> float:
            return self.pos.get((x.market, x.symbol), (0.0,))[0]

        # Cost depends on the size of the trades and the size on what is left after cost: iterate to the fixed point.
        cost = 0.0
        for _ in range(50):
            sizes = [(abs(w * (equity - cost) - held(x) * x.px(i)), FEE[x.market] + slippage(x, i)) for _, x, w in todo]
            cost = sum(size * rate for size, rate in sizes)
        for oid, x, w in todo:
            qty = w * (equity - cost) / x.px(i) - held(x)
            if abs(qty) * x.px(i) > 1e-9:
                self.fill(oid, day, (x.market, x.symbol), qty, x.px(i), slippage(x, i), "trade")
            self.db.execute("UPDATE orders SET status='filled' WHERE id=?", (oid,))

    def order(self, m: Market, i: int, due: str, targets: Mapping[tuple, float], limit: float | None) -> None:
        """Write tomorrow's orders. Above the gross limit every opening order is refused, closing ones are not."""
        gross = sum(abs(w) for w in targets.values())
        refused = limit is not None and gross > limit + 1e-9
        if refused:
            self.event(m.days[i], "limit", f"gross {gross:.2f} above {limit:.2f}, orders refused")
        for key in sorted(targets.keys() | self.pos.keys()):
            w = targets.get(key, 0.0)
            bad = refused and w != 0.0
            self.db.execute(
                "INSERT INTO orders (book, signal_day, due_day, market, symbol, target, status, reason) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (self.id, m.days[i], due, *key, w, "rejected" if bad else "pending", "gross limit" if bad else None),
            )

    def trip(self, day: str) -> None:
        """Latch the kill switch when the drawdown is past its limit, and cancel everything still open."""
        eq = self.value()
        if killed(self.db, self.id) or eq >= self.peak * (1 - self.spec["max_drawdown"]):
            return
        self.event(day, "kill", f"drawdown {1 - eq / self.peak:.1%} passed {self.spec['max_drawdown']:.0%}")
        self.db.execute(
            "UPDATE orders SET status='cancelled', reason='kill switch' WHERE book=? AND status='pending'", (self.id,)
        )

    def save(self, day: str) -> float:
        eq = self.value()
        self.peak = max(self.peak, eq)
        open_pl = sum(q * (px - avg) for q, avg, px in self.pos.values())
        s = self.sums
        self.db.execute(
            "INSERT INTO equity VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self.id, day, eq, self.cash, s["realized"], open_pl, s["fees"], s["slippage"], s["funding"], self.peak),
        )
        self.db.execute("DELETE FROM positions WHERE book=?", (self.id,))
        self.db.executemany(
            "INSERT INTO positions VALUES (?,?,?,?,?,?)", [(self.id, *k, *v) for k, v in self.pos.items()]
        )
        self.day = day
        return eq


def _first(m: Market, spec: Mapping) -> int:
    """Index of the start day; one past the end on the eve, when only the first orders are written."""
    return m.index[_shift(spec["start"], -1)] + 1


def recorded(db: sqlite3.Connection, book: str) -> dict[str, str]:
    """The target of every finished day as it was written down, by day."""
    return dict(db.execute("SELECT day, target FROM signals WHERE book=?", (book,)).fetchall())


def targets_since(m: Market, spec: Mapping, done: Mapping[str, str]) -> dict[str, dict[tuple, float] | None]:
    """Every daily target since the day before the start. Replayed from the start because some rules keep state.

    ``done`` are the recorded targets. A rule with a ``follow`` goes on from those: after a revision of the past its own
    replay could say flat while the ledger still holds the position, and the exit would never come.
    """
    rule, a = make(spec["strategy"], spec["params"]), _first(m, spec)
    follow, last = getattr(rule, "follow", None), (a - 1, [])
    out: dict[str, dict[tuple, float] | None] = {}
    for t in range(a - 1, len(m.days)):
        want = rule(m, t)
        out[m.days[t]] = None if want is None else {(x.market, x.symbol): w for x, w in want}
        if follow and m.days[t] in done:
            target = json.loads(done[m.days[t]])
            last = last if target is None else (t, target)
            follow(m, *last)
    return out


def booked(db: sqlite3.Connection, m: Market, book: str) -> tuple[Market, list[tuple[str, str]]]:
    """The market with the funding this book was really charged, and the (day, symbol) where the source says otherwise now.

    A payment that the source reports late changes the past. The ledger keeps what it booked, so the replay has to pay
    the same rates. Signals still come from the data as it is now, for the ledger and for the replay.
    """
    funding, late = dict(m.funding), []
    for r in db.execute("SELECT day, symbol, rate FROM rates WHERE book=? ORDER BY day, symbol", (book,)):
        i = m.index.get(r["day"])  # None: this market ends before the ledger does
        if i is not None and m.funding.get(r["symbol"], {}).get(i, 0.0) != r["rate"]:
            late.append((r["day"], r["symbol"]))
            if funding.get(r["symbol"]) is m.funding.get(r["symbol"]):
                funding[r["symbol"]] = dict(m.funding.get(r["symbol"], {}))
            funding[r["symbol"]][i] = r["rate"]
    return (replace(m, funding=funding) if late else m), late


def _dump(target: Mapping[tuple, float] | None) -> str:
    return json.dumps(None if target is None else sorted([*k, round(w, 10)] for k, w in target.items()))


def advance(db: sqlite3.Connection, m: Market, spec: Mapping) -> list[str]:
    """Bring one book up to the last day of the market. Safe to run twice: a finished day is never redone.

    All of it is one transaction that holds the write lock from the first read. A crash leaves the book as it was, and
    a second run waits and then goes on from what the first one wrote.
    """
    done = recorded(db, spec["id"])
    wanted = targets_since(m, spec, done)  # slow, so before the lock
    db.execute("BEGIN IMMEDIATE")  # an error when the caller has unsaved writes; those are left as they are
    with db:
        if (now := recorded(db, spec["id"])) != done:  # another run went on in the meantime
            wanted = targets_since(m, spec, now)
        return _advance(Book(db, spec), m, spec, wanted)


def _advance(book: Book, m: Market, spec: Mapping, wanted: Mapping[str, dict[tuple, float] | None]) -> list[str]:
    db, done, first = book.db, [], _first(m, spec)
    # Every finished day has a signal, the eve too, which has no equity row yet.
    seen = db.execute("SELECT MAX(day) AS d FROM signals WHERE book=?", (book.id,)).fetchone()["d"]
    if seen and seen > m.days[-1]:
        return []  # an older snapshot: nothing to do, and nothing it says about the past counts
    for day, target in wanted.items():
        old = db.execute("SELECT target FROM signals WHERE book=? AND day=?", (book.id, day)).fetchone()
        if old and old["target"] != _dump(target):
            book.event(day, "revised", "the source changed a past price; the recorded order stands")
    for day, symbol in booked(db, m, book.id)[1]:
        book.event(day, "late funding", f"{symbol}: the source changed a past rate; the ledger keeps what it booked")
    for i in range(first - 1 if seen is None else m.index[seen] + 1, len(m.days)):
        day, due = m.days[i], (m.days[i + 1] if i + 1 < len(m.days) else _shift(m.days[i], 1))
        if i >= first:
            book.mark(m, i)
            book.trip(day)  # before the orders of this close, so a book that is being stopped opens nothing
            book.execute(m, i)
            book.trip(day)
            book.save(day)
            done.append(day)
        target = wanted[day]
        db.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?)", (book.id, day, _dump(target)))
        if killed(db, book.id):
            if book.pos:
                book.order(m, i, due, {}, None)
        elif target is not None:
            book.order(m, i, due, target, spec["max_gross"])
    return done


def _shift(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def bench_returns(m: Market, spec: Mapping) -> list[float]:
    name, start, end = spec["benchmark"], spec["start"], m.days[-1]
    if start >= end:  # the first day only buys at its close; there is no return yet
        return []
    if name == "tbill":
        return tbill(m, start, end)["returns"]
    rule = benchmark(name, spec["params"])
    return simulate(m, rule, start, end)["returns"] if rule else [0.0] * (m.index[end] - m.index[start])


def reconcile(db: sqlite3.Connection, m: Market, spec: Mapping) -> dict:
    """Three independent checks: positions from fills, the profit identity, and the engine's own replay."""
    book, problems = Book(db, spec), []
    if book.day is None:
        return {"ok": True, "problems": [], "days": 0}
    rebuilt: dict[tuple, float] = {}
    for f in db.execute("SELECT market, symbol, qty FROM fills WHERE book=?", (book.id,)):
        key = (f["market"], f["symbol"])
        rebuilt[key] = rebuilt.get(key, 0.0) + f["qty"]
    for key in rebuilt.keys() | book.pos.keys():
        have = book.pos.get(key, (0.0, 0.0, 0.0))
        if abs(rebuilt.get(key, 0.0) - have[0]) * max(have[2], 1e-12) > 1e-6 * spec["capital"]:
            problems.append(f"{key[1]}: fills and position differ")
    row = db.execute("SELECT * FROM equity WHERE book=? AND day=?", (book.id, book.day)).fetchone()
    explained = spec["capital"] + row["realized"] + row["unrealized"] + row["funding"] - row["fees"]
    if abs(explained - row["equity"]) > 1e-6 * spec["capital"]:
        problems.append(f"profit parts give {explained:.4f}, the book says {row['equity']:.4f}")
    # After a kill or a refused order the ledger must differ from the uncontrolled replay, so that check stops there.
    # A kill already cancels the orders of its own day; the other two act on the orders of the day after.
    stop = db.execute("SELECT MIN(day) AS d FROM events WHERE book=? AND kind IN ('limit','revised')", (book.id,))
    dead = killed(db, book.id)
    until, gap = min(book.day, stop.fetchone()["d"] or book.day, _shift(dead, -1) if dead else book.day), 0.0
    if until > spec["start"]:
        growth = 1.0
        rule = make(spec["strategy"], spec["params"])
        charged = booked(db, m, book.id)[0]
        for r in simulate(charged, lambda _, t: rule(m, t), spec["start"], until, net_sizing=True)["returns"]:
            growth *= 1.0 + r
        ledger = db.execute("SELECT equity FROM equity WHERE book=? AND day=?", (book.id, until)).fetchone()["equity"]
        gap = ledger / spec["capital"] / growth - 1.0 if growth > 0 else 0.0
        if abs(gap) > 1e-6:
            problems.append(f"ledger and engine differ by {gap:.3%}")
    return {"ok": not problems, "problems": problems, "replay_gap": gap, "checked_until": until}


def summary(db: sqlite3.Connection, m: Market, spec: Mapping) -> dict:
    rows = db.execute("SELECT * FROM equity WHERE book=? ORDER BY day", (spec["id"],)).fetchall()
    if not rows:
        return {"id": spec["id"], "days": 0}
    last, growth = rows[-1], 1.0
    for r in bench_returns(m, spec):
        growth *= 1.0 + r
    worst, peak = 0.0, spec["capital"]
    for r in rows:
        peak = max(peak, r["equity"])
        worst = max(worst, 1 - r["equity"] / peak)
    count = dict(
        db.execute("SELECT status, COUNT(*) FROM orders WHERE book=? GROUP BY status", (spec["id"],)).fetchall()
    )
    cap = spec["capital"]
    return {
        "id": spec["id"],
        "days": len(rows) - 1,
        "day": last["day"],
        "net_return": last["equity"] / cap - 1,
        "benchmark_return": growth - 1,
        "max_drawdown": worst,
        "equity": last["equity"],
        # Slippage is inside realized and unrealized; it is taken out of the price part so each cost is seen once.
        "attribution": {
            "price": (last["realized"] + last["unrealized"] + last["slippage"]) / cap,
            "funding": last["funding"] / cap,
            "fees": -last["fees"] / cap,
            "slippage": -last["slippage"] / cap,
        },
        "realized": last["realized"],
        "unrealized": last["unrealized"],
        "orders": count,
        "killed": killed(db, spec["id"]),
        "positions": [
            (r["market"], r["symbol"], r["qty"] * r["last"] / last["equity"])
            for r in db.execute("SELECT * FROM positions WHERE book=? ORDER BY market, symbol", (spec["id"],))
        ],
        "returns": [b["equity"] / a["equity"] - 1 for a, b in pairwise(rows)],
    }


def load_books(path: str | Path) -> Sequence[Mapping]:
    reg = json.loads(Path(path).read_text())
    return [{**reg["defaults"], **b} for b in reg["books"]]
