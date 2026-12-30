"""Paper broker, risk views, daily run and registries. Made-up markets, no network."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

DESK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DESK), str(DESK.parent), str(DESK / "tests")]

import collect  # noqa: E402
import daily  # noqa: E402
import drill  # noqa: E402
import engine  # noqa: E402
import paper  # noqa: E402
import risk  # noqa: E402
import rules  # noqa: E402
from desk_test import days_from, market, random_market  # noqa: E402

BOOKS = paper.load_books(DESK / "registry/books.json")


def spec(strategy="S06", start="2018-02-10", **kw):
    params = kw.pop("params", {"n": 10, "target": 0.4})
    base = {"id": "T", "strategy": strategy, "params": params, "benchmark": "btc_hold", "start": start}
    return {**base, "capital": 10_000, "max_drawdown": 0.25, "max_gross": 1.5, **kw}


def steady(n=60, crash=None):
    c = [100.0 * (1 + 0.001 * (i % 2)) for i in range(n)]
    if crash:
        c[crash:] = [x * 0.6 for x in c[crash:]]
    return market({"BTCUSDT": c})


class PaperTest(unittest.TestCase):
    def test_every_registered_book_reconciles_with_the_engine(self):
        m = random_market(700)
        for s in BOOKS:
            db, s = paper.connect(":memory:"), {**s, "start": m.days[500], "max_drawdown": 10.0}
            paper.advance(db, m, s)
            r = paper.reconcile(db, m, s)
            self.assertTrue(r["ok"], (s["id"], r))
            self.assertEqual(r["checked_until"], m.days[-1])
            got = paper.summary(db, m, s)
            self.assertAlmostEqual(sum(got["attribution"].values()), got["net_return"], places=9)

    def test_the_eve_only_writes_orders(self):
        db, m = paper.connect(":memory:"), steady()
        s = spec(start=paper._shift(m.days[-1], 1))
        self.assertEqual(paper.advance(db, m, s), [])
        self.assertEqual(db.execute("SELECT status, due_day FROM orders").fetchall()[0][:], ("pending", s["start"]))
        self.assertTrue(paper.reconcile(db, m, s)["ok"])
        self.assertEqual(paper.summary(db, m, s)["days"], 0)

    def test_the_first_day_follows_the_eve(self):
        m, db = steady(), paper.connect(":memory:")
        s = spec(start=m.days[50])
        for n in (50, 50, 51, 52, 60):  # the eve, the same evening again, then the days after it
            seen = engine.Market(
                m.days[:n], [engine.Inst("spot", "BTCUSDT", 0, m.spot[0].close[:n], [2e8] * n)], [], {}, {}
            )
            paper.advance(db, seen, s)
        self.assertEqual(db.execute("SELECT MIN(day), COUNT(*) FROM equity").fetchone()[:], (m.days[50], 10))
        self.assertEqual(db.execute("SELECT MIN(day) FROM fills").fetchone()[0], m.days[50])
        self.assertTrue(paper.reconcile(db, m, s)["ok"])
        whole = paper.connect(":memory:")
        paper.advance(whole, m, s)
        q = "SELECT equity FROM equity ORDER BY day DESC LIMIT 1"
        self.assertAlmostEqual(db.execute(q).fetchone()[0], whole.execute(q).fetchone()[0], places=6)

    def test_nothing_is_bought_at_the_close_that_trips_the_switch(self):
        db, m, s = paper.connect(":memory:"), steady(crash=50), spec(max_drawdown=0.2)
        paper.advance(db, m, s)
        self.assertEqual(paper.killed(db, "T"), m.days[50])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM fills WHERE day=?", (m.days[50],)).fetchone()[0], 0)
        status = {r[0] for r in db.execute("SELECT status FROM orders WHERE due_day=?", (m.days[50],))}
        self.assertEqual(status, {"cancelled"})

    def test_a_hedge_is_not_opened_with_one_leg(self):
        spot, perp = [1.0] * 12, [1.0] * 5
        m = market({"A": spot}, {"A": perp})
        both = lambda mk, t: [(mk.spot[0], 0.5), (mk.perp[0], -0.5)]  # noqa: E731
        self.assertEqual(engine.simulate(m, both, m.days[5], m.days[8])["held"], [])
        self.assertEqual(len(engine.simulate(m, both, m.days[2], m.days[3])["held"]), 2)
        db = paper.connect(":memory:")
        book = paper.Book(db, spec())
        book.order(m, 4, m.days[5], {("spot", "A"): 0.5, ("perp", "A"): -0.5}, 1.5)
        book.execute(m, 5)
        self.assertEqual(book.pos, {})
        reasons = {r[0] for r in db.execute("SELECT reason FROM orders")}
        self.assertEqual(reasons, {"no price", "hedge has no price"})

    def test_a_pair_of_perpetuals_is_not_opened_with_one_leg(self):
        pair = {("perp", "BTCUSDT"): 0.5, ("perp", "ETHUSDT"): -0.5}
        self.assertEqual(engine.lone_legs(pair, lambda k: k[1] == "BTCUSDT"), {("perp", "BTCUSDT")})
        carry = {("spot", "A"): 0.3, ("perp", "A"): -0.3, ("spot", "B"): 0.3, ("perp", "B"): -0.3}
        self.assertEqual(engine.lone_legs(carry, lambda k: k != ("perp", "B")), {("spot", "B")})
        self.assertEqual(engine.lone_legs(carry, lambda k: True), set())

    def test_late_funding_is_kept_on_record_and_reconciles(self):
        def hold(rate):
            m = market({"BTCUSDT": [100.0] * 80}, vol=1e9, perp={"BTCUSDT": [100.0] * 80})
            m.funding["BTCUSDT"] = {i: 0.001 for i in range(80)} | {60: rate}
            return m

        real = paper.make
        # The rule looks at the late payment too, so its next order follows the corrected rate.
        paper.make = lambda *_: (
            lambda mk, t: [(mk.perp[0], -0.5 if mk.funding["BTCUSDT"].get(60, 0) < 0.002 or t < 60 else -0.3)]
        )
        try:
            m = hold(0.0)
            short = market({"BTCUSDT": [100.0] * 61}, vol=1e9, perp={"BTCUSDT": [100.0] * 61})
            short.funding["BTCUSDT"] = {i: 0.001 for i in range(60)} | {60: 0.0}
            db, s = paper.connect(":memory:"), spec(start=m.days[41])
            # The signal of day 60 is only taken after the payment arrived.
            paper.make, plain = (lambda *_: lambda mk, t: [(mk.perp[0], -0.5)] if t < 60 else None), paper.make
            paper.advance(db, short, s)
            paper.make = plain
            db.execute("DELETE FROM signals WHERE day=?", (short.days[60],))
            db.execute(
                "INSERT INTO signals VALUES (?,?,?)",
                (s["id"], short.days[60], paper._dump({("perp", "BTCUSDT"): -0.3})),
            )
            paper.Book(db, s).order(short, 60, m.days[61], {("perp", "BTCUSDT"): -0.3}, None)
            self.assertEqual(paper.booked(db, m, s["id"])[1], [])
            db.commit()
            m = hold(0.004)
            paper.advance(db, m, s)
            r = paper.reconcile(db, m, s)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["checked_until"], m.days[-1])
            seen = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            self.assertEqual(paper.advance(db, short, s), [])  # an older snapshot changes nothing
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], seen)
            self.assertEqual(
                [e["day"] for e in db.execute("SELECT day FROM events WHERE kind='late funding'")], [m.days[60]]
            )
        finally:
            paper.make = real

    def test_every_book_has_a_summary_on_its_first_day(self):
        m = random_market(700)
        for s in BOOKS:
            db, s = paper.connect(":memory:"), {**s, "start": m.days[-1]}
            self.assertEqual(paper.advance(db, m, s), [m.days[-1]])
            self.assertTrue(paper.reconcile(db, m, s)["ok"], s["id"])
            got = paper.summary(db, m, s)
            self.assertEqual((got["days"], got["benchmark_return"]), (0, 0.0), s["id"])

    def test_carry_closes_what_it_holds_after_its_entry_was_revised_away(self):
        def seen(n, entry):
            flat = {"BTCUSDT": [100.0] * n}
            rate = lambda i: entry if i <= 40 else 0.04 if i < 60 else -0.2  # noqa: E731
            return market(flat, flat, {"BTCUSDT": {i: rate(i) / 365 for i in range(n)}})

        db = paper.connect(":memory:")
        s = spec("S11", "2018-02-10", params={"n": 30, "enter": 0.08, "leave": 0.0, "reset": 0.25}, benchmark="tbill")
        paper.advance(db, seen(45, 0.09), s)
        self.assertEqual(len(paper.Book(db, s).pos), 2)
        m = seen(80, 0.05)  # with the corrected rates it would never have opened
        paper.advance(db, m, s)
        self.assertTrue(db.execute("SELECT 1 FROM events WHERE kind='revised'").fetchone())
        self.assertEqual(paper.Book(db, s).pos, {})
        self.assertTrue(paper.reconcile(db, m, s)["ok"])

    def test_two_runs_at_once_book_each_day_once(self):
        m, short = (market({"BTCUSDT": [100.0] * n}, vol=1e9) for n in (60, 55))
        real, real_targets = paper.make, paper.targets_since
        paper.make = lambda *_: lambda mk, t: [(mk.spot[0], 0.5)]
        with tempfile.TemporaryDirectory() as folder:
            slow, fast = (paper.connect(f"{folder}/p.db") for _ in range(2))
            s = spec(start=m.days[50])

            def meanwhile(*args):  # the other run, with less data, finishes while this one is still computing
                paper.targets_since = real_targets
                self.assertEqual(paper.advance(fast, short, s), short.days[50:])
                return real_targets(*args)

            paper.targets_since = meanwhile
            try:
                self.assertEqual(paper.advance(slow, m, s), m.days[55:])
                self.assertEqual(paper.advance(fast, m, s), [])
                # A caller's unsaved writes are not thrown away.
                slow.execute("INSERT INTO events VALUES ('x','d','k','unsaved')")
                self.assertRaises(sqlite3.OperationalError, paper.advance, slow, m, {**s, "id": "other"})
                slow.commit()
                self.assertEqual(slow.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                self.assertTrue(paper.reconcile(slow, m, s)["ok"])
                self.assertEqual(slow.execute("SELECT COUNT(*) FROM equity").fetchone()[0], 10)
            finally:
                paper.make, paper.targets_since = real, real_targets
                slow.close()
                fast.close()

    def test_a_slow_build_up_reconciles(self):
        m = market({"BTCUSDT": [100.0] * 80}, vol=1e6)
        real = paper.make
        paper.make = lambda *_: lambda mk, t: [(mk.spot[0], min(1.0, 0.1 * max(1, t - 39)))]
        try:
            db, s = paper.connect(":memory:"), spec(start=m.days[41])
            paper.advance(db, m, s)
            r = paper.reconcile(db, m, s)
            self.assertTrue(r["ok"], r)
            self.assertLess(abs(r["replay_gap"]), 1e-9)
            # One dollar of fees left out everywhere at once passes the profit identity but not the replay.
            db.execute(
                "UPDATE equity SET equity = equity + 1, cash = cash + 1, fees = fees - 1 WHERE day=?", (m.days[-1],)
            )
            r = paper.reconcile(db, m, s)
            self.assertEqual(len(r["problems"]), 1, r)
            self.assertIn("ledger and engine differ", r["problems"][0])
        finally:
            paper.make = real

    def test_a_full_rebalance_never_borrows_cash(self):
        m = market({s: [1.0] * 40 for s in "ABCDE"}, vol=1e6)
        book = paper.Book(paper.connect(":memory:"), spec())
        for i, weights in ((35, (0.2,) * 5), (36, (0.6, 0.1, 0.1, 0.1, 0.1)), (37, (0.0, 0.0, 0.0, 0.0, 1.0))):
            book.order(m, i - 1, m.days[i], {("spot", s): w for s, w in zip("ABCDE", weights, strict=True)}, 1.5)
            book.execute(m, i)
            self.assertGreater(book.cash, -1e-6)

    def test_a_revision_seen_on_a_rerun_is_kept(self):
        db, m, s = paper.connect(":memory:"), steady(), spec()
        paper.advance(db, m, s)
        m.spot[0].close[45] *= 1.4
        paper.advance(db, m, s)
        db.rollback()  # what closing the connection does to anything not committed
        self.assertTrue(db.execute("SELECT 1 FROM events WHERE kind='revised'").fetchone())

    def test_order_waits_a_day_and_pays_its_costs(self):
        db, m, s = paper.connect(":memory:"), steady(), spec()
        s["start"] = m.days[-1]
        short = engine.Market(
            m.days[:-1], [engine.Inst("spot", "BTCUSDT", 0, m.spot[0].close[:-1], [2e8] * 59)], [], {}, {}
        )
        self.assertEqual(paper.advance(db, short, {**s, "start": m.days[-2]})[-1], m.days[-2])
        o = db.execute("SELECT status, signal_day, due_day FROM orders ORDER BY id DESC").fetchone()
        self.assertEqual(tuple(o), ("pending", m.days[-2], m.days[-1]))
        f = db.execute("SELECT * FROM fills").fetchone()
        self.assertAlmostEqual(f["fee"], f["qty"] * f["close"] * 0.001)
        self.assertAlmostEqual(f["price"], f["close"] * 1.0005)

    def test_running_twice_changes_nothing(self):
        db, m, s = paper.connect(":memory:"), steady(), spec()
        self.assertTrue(paper.advance(db, m, s))
        a = [tuple(r) for r in db.execute("SELECT * FROM fills")]
        self.assertEqual(paper.advance(db, m, s), [])
        self.assertEqual(a, [tuple(r) for r in db.execute("SELECT * FROM fills")])

    def test_kill_switch_closes_the_book_and_stays_on(self):
        db, m, s = paper.connect(":memory:"), steady(crash=50), spec(max_drawdown=0.2)
        paper.advance(db, m, s)
        self.assertEqual(paper.killed(db, "T"), m.days[50])
        self.assertEqual(paper.summary(db, m, s)["positions"], [])
        self.assertEqual(db.execute("SELECT MAX(day) FROM fills").fetchone()[0], m.days[51])
        self.assertTrue(paper.reconcile(db, m, s)["ok"])
        self.assertFalse([n for n in dir(paper) if "reset" in n.lower() or "release" in n.lower()])

    def test_kill_switch_survives_a_restart(self):
        db, m, s = paper.connect(":memory:"), steady(crash=50), spec(max_drawdown=0.2)
        inst = m.spot[0]
        for cut in range(52, 61):
            seen = engine.Market(
                m.days[:cut], [engine.Inst("spot", "BTCUSDT", 0, inst.close[:cut], [2e8] * cut)], [], {}, {}
            )
            paper.advance(db, seen, s)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM events WHERE kind='kill'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM fills WHERE day>?", (m.days[51],)).fetchone()[0], 0)

    def test_gross_limit_refuses_opening_orders(self):
        db, m, s = paper.connect(":memory:"), steady(), spec(max_gross=0.5)
        paper.advance(db, m, s)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM fills").fetchone()[0], 0)
        self.assertEqual(
            {r[0] for r in db.execute("SELECT reason FROM orders WHERE status='rejected'")}, {"gross limit"}
        )

    def test_delisting_is_booked_with_the_haircut(self):
        m = market({"A": [100.0] * 150 + [101.0] * 20, "B": [1.0] * 200})
        db, s = (
            paper.connect(":memory:"),
            spec("S01", m.days[165], params={"n": 50, "top": 5}, benchmark="universe_hold"),
        )
        paper.advance(db, m, s)
        f = db.execute("SELECT * FROM fills WHERE kind='delisted'").fetchone()
        self.assertEqual((f["symbol"], f["day"]), ("A", m.days[170]))
        self.assertAlmostEqual(f["price"], 101 * 0.9)
        self.assertTrue(paper.reconcile(db, m, s)["ok"])

    def test_tampering_is_found(self):
        db, m, s = paper.connect(":memory:"), steady(), spec()
        paper.advance(db, m, s)
        db.execute("UPDATE positions SET qty = qty * 1.01")
        self.assertFalse(paper.reconcile(db, m, s)["ok"])
        db.execute("UPDATE positions SET qty = qty / 1.01")
        db.execute("UPDATE equity SET equity = equity * 1.01 WHERE day=?", (m.days[-1],))
        self.assertEqual(len(paper.reconcile(db, m, s)["problems"]), 2)

    def test_a_revised_price_is_flagged_and_the_ledger_stands(self):
        db, m, s = paper.connect(":memory:"), steady(), spec()
        paper.advance(db, m, s)
        m.spot[0].close[45] *= 1.4
        paper.advance(db, m, s)
        self.assertTrue(db.execute("SELECT 1 FROM events WHERE kind='revised'").fetchone())

    def test_drill(self):
        r = drill.drill(steady(crash=50), spec(max_drawdown=0.2))
        self.assertTrue(r["ok"], r)
        self.assertLessEqual(r["with_switch"]["max_dd"], r["without_switch"]["max_dd"] + 0.002)

    def test_no_way_to_send_an_order(self):
        for f in DESK.glob("*.py"):
            text = f.read_text().lower()
            for word in ("api/v3/order", "fapi/v1/order", "hmac", "x-mbx-apikey", "listenkey", "os.environ"):
                self.assertNotIn(word, text, f.name)


class RiskTest(unittest.TestCase):
    def test_hedged_book_only_fears_the_basis(self):
        pos = [("spot", "A", 0.6), ("perp", "A", -0.6)]
        self.assertAlmostEqual(risk.exposure(pos)["net"], 0.0)
        self.assertAlmostEqual(risk.exposure(pos)["gross"], 1.2)
        s = risk.stress(pos)
        self.assertAlmostEqual(s["all coins -30 %"], 0.0)
        self.assertAlmostEqual(s["spot falls 10 % more than perpetuals"], -0.06)
        self.assertAlmostEqual(s["funding -0.3 % a day for 7 days"], -0.6 * 0.021)
        self.assertEqual(risk.exposure([])["largest"], None)
        s = risk.stress([("perp", "A", 0.5), ("perp", "B", -0.5)])
        self.assertAlmostEqual(s["funding -0.3 % a day for 7 days"], 0.0)  # the long receives what the short pays

    def test_window_must_be_covered(self):
        d = days_from("2020-01-01", 5)
        self.assertAlmostEqual(risk.window_return(d, [0, 0.1, 0.1, 0, 0], d[1], d[2]), 0.21)
        self.assertIsNone(risk.window_return(d, [0] * 5, "2019-12-31", d[2]))

    def test_tail_and_mix(self):
        t = risk.tail([-0.05] * 5 + [0.01] * 95)
        self.assertAlmostEqual(t["cvar95"], 0.05)
        self.assertEqual(set(risk.tail([-0.125] * 30).values()), {0.125})
        m = risk.mix({"a": [0.01, -0.01] * 50, "b": [0.02, -0.02, -0.02, 0.02] * 25, "cash": [0.0] * 100})
        self.assertEqual(set(m["weights"]), {"a", "b"})
        self.assertGreater(m["weights"]["a"], m["weights"]["b"])


class DailyTest(unittest.TestCase):
    def raw(self, today=100, btc=True):
        db = collect.connect(":memory:")
        for day, n in (("2026-01-01", 100), ("2026-01-02", today)):
            rows = [("spot", f"S{i}USDT", day, 1, 1, 1, 1, 1) for i in range(n)]
            db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?)", rows)
            if btc:
                db.execute("INSERT INTO bars VALUES ('perp','BTCUSDT',?,1,1,1,1,1)", (day,))
                db.execute("INSERT INTO funding VALUES ('BTCUSDT',?,0,3)", (day,))
        return db

    def test_incomplete_days_are_not_traded(self):
        self.assertTrue(daily.check_data(self.raw(), "2026-01-02"))  # only warnings: macro is missing
        self.assertRaises(daily.DataNotReady, daily.check_data, self.raw(today=90), "2026-01-02")
        self.assertRaises(daily.DataNotReady, daily.check_data, self.raw(today=0), "2026-01-02")
        self.assertRaises(daily.DataNotReady, daily.check_data, self.raw(btc=False), "2026-01-02")
        db = self.raw()
        db.execute("INSERT INTO runs VALUES ('2026-01-03','spot',1,?)", (json.dumps({"S1USDT": "timeout"}),))
        self.assertRaises(daily.DataNotReady, daily.check_data, db, "2026-01-02", ["S1USDT"])
        self.assertTrue(daily.check_data(db, "2026-01-02", ["S2USDT"]))

    def test_what_is_held_or_ordered_must_have_its_rows(self):
        db = self.raw()
        keys = [("spot", "S1USDT"), ("perp", "BTCUSDT")]
        self.assertTrue(daily.check_data(db, "2026-01-02", open_keys=keys))
        db.execute("UPDATE funding SET n=1 WHERE day='2026-01-02'")
        self.assertRaises(daily.DataNotReady, daily.check_data, db, "2026-01-02", open_keys=keys)
        db = self.raw()
        db.execute("DELETE FROM bars WHERE symbol='S1USDT' AND day='2026-01-02'")
        self.assertRaises(daily.DataNotReady, daily.check_data, db, "2026-01-02", open_keys=keys)
        db.execute("DELETE FROM bars WHERE symbol='S1USDT' AND day='2026-01-01'")  # still gone a day later: delisted
        self.assertTrue(daily.check_data(db, "2026-01-02", open_keys=keys))
        db.execute("INSERT INTO bars VALUES ('perp','GONE','2025-12-31',1,1,1,1,1)")
        db.execute("INSERT INTO funding VALUES ('GONE','2025-12-31',0,3)")  # its funding ended with it
        self.assertTrue(daily.check_data(db, "2026-01-02", open_keys=[("perp", "GONE")]))

    def test_days_made_up_after_a_pause_are_checked_too(self):
        db = self.raw(today=50)
        db.executemany(
            "INSERT INTO bars VALUES ('spot',?, '2026-01-03',1,1,1,1,1)", [(f"S{i}USDT",) for i in range(50)]
        )
        db.execute("INSERT INTO bars VALUES ('perp','BTCUSDT','2026-01-03',1,1,1,1,1)")
        db.execute("INSERT INTO funding VALUES ('BTCUSDT','2026-01-03',0,3)")
        self.assertTrue(daily.check_data(db, "2026-01-03"))
        self.assertRaises(daily.DataNotReady, daily.check_data, db, "2026-01-03", since="2026-01-02")
        db = self.raw()
        db.executemany(
            "INSERT INTO bars VALUES ('spot',?,'2026-01-03',1,1,1,1,1)", [(f"S{i}USDT",) for i in range(100)]
        )
        db.execute("INSERT INTO bars VALUES ('perp','BTCUSDT','2026-01-03',1,1,1,1,1)")
        db.execute("INSERT INTO funding VALUES ('BTCUSDT','2026-01-03',0,3)")
        self.assertTrue(daily.check_data(db, "2026-01-03", since="2026-01-02"))
        db.execute("DELETE FROM funding WHERE day='2026-01-02'")
        self.assertRaises(daily.DataNotReady, daily.check_data, db, "2026-01-03", since="2026-01-02")

    def test_order_book_statistics(self):
        book = {"bids": [["99.9", "10"], ["98", "100"]], "asks": [["100.1", "5"], ["100.9", "5"], ["150", "9"]]}
        bid, ask, spread, below, above = collect.book_stats(book)
        self.assertEqual((bid, ask), (99.9, 100.1))
        self.assertAlmostEqual(spread, 20.0)
        self.assertAlmostEqual(below, 999.0)
        self.assertAlmostEqual(above, 1005.0)

    def test_carry_needs_to_pay_for_its_round_trip(self):
        n = 200
        m = market({"A": [1.0] * n}, {"A": [1.0] * n}, {"A": {i: 0.0001 for i in range(n)}})
        r = daily.carry_table(m, n - 1, 0.04)[0]
        self.assertAlmostEqual(r["gross"], 0.0365 / 1.5)
        self.assertAlmostEqual(r["cost"], 2 * 0.0025 * 365 / 30 / 1.5)
        self.assertLess(r["lead"], 0)

    def test_report_keeps_the_two_kinds_of_money_apart(self):
        m = random_market(700)
        s = {**BOOKS[0], "start": m.days[600]}
        db = paper.connect(":memory:")
        paper.advance(db, m, s)
        rows = [paper.summary(db, m, s), {"id": "S02-A", "days": 0}]
        view = {"btc": 1.0, "btc_7d": 0.0, "breadth": 0.5, "vol_now": 0.4, "vol_next": 0.4, "fear_greed": 50,
                "dollar_below_average": True, "bill": 0.04, "carry": [], "spreads": [], "wider_than_assumed": []}  # fmt: skip
        text = daily.report("2026-01-02", rows, view, {"S01-A": {"ok": False, "problems": ["x"]}}, ["w"])
        for part in range(1, 9):
            self.assertIn(f"## {part}. ", text)
        self.assertIn("กำไรขาดทุนจากการเทรดเงินจริง: ไม่มี", text)
        self.assertIn("กระทบยอดไม่ตรง 1 เล่ม", text)
        self.assertIn("ยังไม่ตัดสิน 2 ตัว (S11, S12)", text)
        text = daily.report("2026-01-02", [{**rows[0], "id": "S12-A", "killed": "2026-01-01"}], view, {}, [])
        self.assertIn("ยังไม่ตัดสิน 1 ตัว (S11)", text)
        self.assertRegex(text, r"\| S12 .*\| ไม่ผ่าน \|")


class RegistryTest(unittest.TestCase):
    def rows(self, name, key):
        return json.loads((DESK / f"registry/{name}.json").read_text())[key]

    def test_registries_agree(self):
        root = DESK.parents[2]
        exp = {e["id"]: e for e in self.rows("experiments", "experiments")}
        self.assertEqual(len(exp), len(self.rows("experiments", "experiments")))
        for e in exp.values():
            self.assertTrue((root / e["report"]).exists(), e["report"])
        strategies = self.rows("strategies", "strategies")
        for s in strategies:
            for ev in s["evidence"]:
                self.assertEqual(exp[ev["experiment"]]["result"], s["status"])
            if s["status"] in ("paper", "validated"):
                self.assertFalse(any(ev["failed_gate_points"] for ev in s["evidence"]), s["id"])
        by_id = {s["id"]: s for s in strategies}
        ids = [b["id"] for b in BOOKS]
        self.assertEqual(len(ids), len(set(ids)))
        for b in BOOKS:
            self.assertIn(b["params"], by_id[b["strategy"]]["variants"])
            rules.benchmark(b["benchmark"], b["params"])
        for d in self.rows("datasets", "datasets"):
            self.assertIn(d["terms_checked"], ("read", "reported"))
            self.assertIsInstance(d["redistribute"], bool)
        for p in self.rows("products", "products"):
            self.assertIsInstance(p["sales"], list)


if __name__ == "__main__":
    unittest.main()
