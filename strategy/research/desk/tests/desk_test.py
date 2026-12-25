"""Stdlib unittest suite of the quant desk: collector parsing, engine, rules and runner. No network."""

from __future__ import annotations

import datetime as dt
import io
import json
import math
import random
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path

DESK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DESK), str(DESK.parent)]

import collect  # noqa: E402
import engine  # noqa: E402
import round1  # noqa: E402
import round2  # noqa: E402
import rules  # noqa: E402

REG = json.loads((DESK / "registry/strategies.json").read_text())


def days_from(first: str, n: int) -> list[str]:
    d = dt.date.fromisoformat(first)
    return [(d + dt.timedelta(days=i)).isoformat() for i in range(n)]


def market(spot=None, perp=None, funding=None, macro=None, first="2018-01-01", vol=200e6) -> engine.Market:
    """Made-up market: {symbol: closes} from day 0, all as liquid as ``vol``."""
    series = {"spot": spot or {}, "perp": perp or {}}
    n = max(len(c) for part in series.values() for c in part.values())
    insts = {k: [engine.Inst(k, s, 0, list(c), [vol] * len(c)) for s, c in v.items()] for k, v in series.items()}
    return engine.Market(days_from(first, n), insts["spot"], insts["perp"], funding or {}, macro or {})


def fixed(weights):
    """A rule that always wants the same spot weights."""
    return lambda m, t: [(x, w) for s, w in weights.items() if (x := m.find("spot", s, t))]


class CollectorTest(unittest.TestCase):
    def test_coins_and_non_coins(self):
        for good in ("BTC", "JUP", "SYRUP", "1000SATS"):
            self.assertTrue(collect.is_coin(good), good)
        for bad in ("USDC", "EUR", "PAXG", "WBTC", "BTCUP", "ETHBEAR"):
            self.assertFalse(collect.is_coin(bad), bad)

    def test_open_bar_is_dropped_and_microseconds_accepted(self):
        day = collect.day_ms("2025-01-01")

        def row(ms, scale=1, close="2"):
            return [ms * scale, "1", "3", "1", close, "9", (ms + collect.DAY_MS - 1) * scale, "50"]

        rows = [row(day), row(day + collect.DAY_MS, 1000), row(day + 2 * collect.DAY_MS), row(day, 1, "0")]
        got = collect.closed_bars(rows, day + 2 * collect.DAY_MS + 5)
        self.assertEqual([g[0] for g in got], ["2025-01-01", "2025-01-02"])
        self.assertEqual(got[0][1:], (1.0, 3.0, 1.0, 2.0, 50.0))

    def test_midnight_funding_belongs_to_the_day_that_ended(self):
        d = collect.day_ms("2024-05-02")
        h = 3_600_000
        got = collect.funding_by_day([(d, 0.1), (d + 8 * h, 0.2), (d + 16 * h, 0.3), (d + 24 * h, 0.4)], d + 24 * h)
        self.assertEqual(got["2024-05-01"], (0.1, 1))
        self.assertAlmostEqual(got["2024-05-02"][0], 0.9)

    def test_official_pages(self):
        text = 'Date,"13 WEEKS BANK DISCOUNT","13 WEEKS COUPON EQUIVALENT"\n01/02/2024,5.2,5.40\n01/03/2024,,N/A\n'
        self.assertEqual(collect.parse_treasury(text), [("2024-01-02", 5.4)])
        page = '<th id="a"> 2-JAN-24</th><td headers="x"> 119.5 </td><th> 3-JAN-24 </th><td>  ND</td>'
        self.assertEqual(collect.parse_h10(page), [("2024-01-02", 119.5)])

    def test_only_https_is_opened(self):
        for url in ("file:///etc/hosts", "http://127.0.0.1/", "ftp://127.0.0.1/"):
            self.assertRaises(ValueError, collect.http_get, url)
            self.assertRaises(urllib.error.URLError, collect.HTTPS.open, url)

    def test_a_ticker_is_asked_again_when_it_trades_again(self):
        db, asked, real = collect.connect(":memory:"), [], collect.fetch_bars
        db.executemany("INSERT INTO gone VALUES ('perp',?,'2026-05-20')", [("BACK",), ("DEAD",)])
        collect.fetch_bars = lambda market, sym, since, now_ms: asked.append(sym) or []
        try:
            collect.collect_bars(db, "perp", ["BACK", "DEAD"], collect.day_ms("2026-06-01"), 1, {"BACK"})
        finally:
            collect.fetch_bars = real
        self.assertEqual(asked, ["BACK"])
        db.execute("INSERT INTO bars VALUES ('perp','BACK','2026-05-30',1,1,1,1,1)")
        collect.fetch_bars = lambda market, sym, since, now_ms: [("2026-05-31", 1, 1, 1, 1, 1)]
        try:
            collect.collect_bars(db, "perp", ["BACK"], collect.day_ms("2026-06-01"), 1, {"BACK"})
        finally:
            collect.fetch_bars = real
        self.assertEqual(db.execute("SELECT symbol FROM gone").fetchall(), [("DEAD",)])

    def test_a_late_funding_payment_completes_its_day(self):
        db, since, real = collect.connect(":memory:"), [], collect.fetch_funding
        for d, n in (("2026-05-30", 3), ("2026-05-31", 1)):
            db.execute("INSERT INTO bars VALUES ('perp','A',?,1,1,1,1,1)", (d,))
            db.execute("INSERT INTO funding VALUES ('A',?,0.1,?)", (d, n))
        collect.fetch_funding = lambda sym, first, now_ms: since.append(first) or {"2026-05-31": (0.3, 3)}
        try:
            collect.collect_funding(db, ["A"], collect.day_ms("2026-06-01"), 1)
        finally:
            collect.fetch_funding = real
        self.assertEqual(since, ["2026-05-24"])
        self.assertEqual(db.execute("SELECT rate, n FROM funding WHERE day='2026-05-31'").fetchone(), (0.3, 3))

    def test_zip_header_is_skipped(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.csv", "open_time,open\n1,2\n")
        self.assertEqual(collect.zip_rows(buf.getvalue()), [["1", "2"]])


class EngineTest(unittest.TestCase):
    def test_gap_starts_a_new_instrument(self):
        index = {d: i for i, d in enumerate(days_from("2018-01-01", 5))}
        rows = [("A", "2018-01-01", 1.0, 1.0), ("A", "2018-01-02", 2.0, 1.0), ("A", "2018-01-04", 9.0, 1.0)]
        a, b = engine.runs_of(rows, "spot", index)
        self.assertEqual((a.start, a.end, b.start), (0, 1, 3))
        self.assertRaises(IndexError, b.px, 1)
        self.assertIsNone(b.closes(3, 2))

    def test_hold_pays_one_entry_and_follows_the_price(self):
        m = market({"A": [100, 100, 110, 121]})
        r = engine.simulate(m, fixed({"A": 1.0}), "2018-01-02", "2018-01-04")
        # Entry on 2 January at 15 bps (10 fee + 5 slippage), then +10 % twice with nothing to rebalance.
        self.assertAlmostEqual(r["returns"][0], (1 - 0.0015) * 1.1 - 1)
        self.assertAlmostEqual(r["returns"][1], 0.1)
        self.assertAlmostEqual(r["parts"]["fee"], -0.001)
        self.assertAlmostEqual(r["parts"]["slippage"], -0.0005)

    def test_signal_trades_one_day_later(self):
        # The rule buys after seeing the jump on day 2; it trades on day 3 and earns only from day 4.
        m = market({"A": [100, 100, 200, 400, 440]})

        def jump(mk, t):
            x = mk.spot[0]
            return [(x, 1.0)] if t >= 1 and x.px(t) > x.px(t - 1) else []

        r = engine.simulate(m, jump, "2018-01-02", "2018-01-05")["returns"]
        self.assertEqual(r[0], 0.0)
        self.assertAlmostEqual(r[1], -0.0015)
        self.assertAlmostEqual(r[2], 0.1)

    def test_rebalancing_is_charged_on_drifted_weights(self):
        m = market({"A": [100, 100, 200, 200], "B": [100, 100, 100, 100]})
        r = engine.simulate(m, fixed({"A": 0.5, "B": 0.5}), "2018-01-02", "2018-01-04")
        # After A doubles the weights are 2/3 and 1/3: bringing both back trades 1/3 of the book.
        self.assertAlmostEqual(r["returns"][0], (1 - 0.0015) * 1.5 * (1 - 0.0015 / 3) - 1)

    def test_delisting_costs_ten_percent_and_frees_the_cash(self):
        m = market({"A": [100, 100, 100], "B": [1] * 6})
        r = engine.simulate(m, fixed({"A": 1.0}), "2018-01-02", "2018-01-06")
        self.assertAlmostEqual(r["returns"][1], -0.10)
        self.assertEqual(r["returns"][2:], [0.0, 0.0])
        self.assertAlmostEqual(r["parts"]["delisting"], -0.10)

    def test_short_perpetual_receives_funding(self):
        m = market({"A": [100] * 4}, {"A": [100] * 4}, {"A": {2: 0.01, 3: 0.01}})
        r = engine.simulate(m, lambda mk, t: [(mk.perp[0], -1.0)], "2018-01-02", "2018-01-04")
        self.assertAlmostEqual(r["parts"]["funding"], 0.02, places=3)
        self.assertGreater(r["returns"][1], 0.0099)

    def test_book_can_be_wiped_out_but_not_below_zero(self):
        m = market({"A": [1] * 5}, {"A": [100, 100, 250, 300, 300]})
        r = engine.simulate(m, lambda mk, t: [(mk.perp[0], -1.0)], "2018-01-02", "2018-01-05")["returns"]
        self.assertEqual(r, [-1.0, 0.0, 0.0])

    def test_slippage_tiers(self):
        for vol, want in ((150e6, 0.0005), (50e6, 0.0010), (1e6, 0.0025)):
            self.assertEqual(engine.slippage(market({"A": [1, 1]}, vol=vol).spot[0], 1), want)

    def test_universe_needs_history_and_refreshes_monthly(self):
        m = market({"OLD": [1.0] * 200, "ALSO": [1.0] * 200})
        young = engine.Inst("spot", "NEW", 40, [1.0] * 160, [900e6] * 160)
        m = engine.Market(m.days, [*m.spot, young], [], {}, {})
        # NEW has 90 bars on 9 May (index 128); it can only join at the refresh of 1 June.
        self.assertNotIn(young, m.ranked(m.index["2018-05-31"]))
        self.assertIs(m.ranked(m.index["2018-06-01"])[0], young)

    def test_tbill_uses_the_last_published_yield(self):
        m = market({"A": [1] * 4}, macro={"TBILL3M": ([-3, 2], [3.65, 7.30])})
        r = engine.tbill(m, "2018-01-01", "2018-01-04")["returns"]
        for got, want in zip(r, (1e-4, 1e-4, 2e-4), strict=True):
            self.assertAlmostEqual(got, want)


def random_market(n=900, seed=3, first="2020-01-01"):
    """Forty made-up coins, some delisted, with perpetuals, funding and a macro series."""
    rng = random.Random(seed)

    def walk(length):
        p, out = 100.0, []
        for _ in range(length):
            p *= math.exp(rng.gauss(0, 0.04))
            out.append(p)
        return out

    names = ["BTCUSDT", "ETHUSDT"] + [f"C{i:02d}USDT" for i in range(38)]
    spot = {s: walk(n if i < 30 else rng.randrange(300, n)) for i, s in enumerate(names)}
    perp = {s: [c * (1 + rng.gauss(0, 0.001)) for c in spot[s]] for s in names[:15]}
    m = market(spot, perp, {s: {i: rng.gauss(2e-4, 4e-4) for i in range(n)} for s in perp}, first=first)
    for x in [*m.spot, *m.perp]:
        x.volume = [rng.uniform(5e6, 300e6) for _ in x.close]
    m.macro = {
        "USDBROAD": (list(range(n)), [100 + rng.gauss(0, 1) for _ in range(n)]),
        "TBILL3M": (list(range(n)), [4.0] * n),
    }
    return m


def cut(m: engine.Market, t: int) -> engine.Market:
    """The same market as someone saw it at the close of day t."""

    def part(xs):
        return [
            engine.Inst(x.market, x.symbol, x.start, x.close[: t - x.start + 1], x.volume[: t - x.start + 1])
            for x in xs
            if x.start <= t
        ]

    macro = {k: ([i for i in ix if i <= t], v[: sum(i <= t for i in ix)]) for k, (ix, v) in m.macro.items()}
    funding = {s: {i: r for i, r in f.items() if i <= t} for s, f in m.funding.items()}
    return engine.Market(m.days[: t + 1], part(m.spot), part(m.perp), funding, macro)


class RulesTest(unittest.TestCase):
    def test_no_rule_reads_the_future(self):
        m = random_market()
        for s in REG["strategies"]:
            for v in s["variants"]:
                seen = 0
                for t in range(500, 880, 19):
                    a = rules.make(s["id"], v)(m, t)
                    b = rules.make(s["id"], v)(cut(m, t), t)
                    key = lambda ws: None if ws is None else [(x.market, x.symbol, round(w, 12)) for x, w in ws]  # noqa: E731
                    self.assertEqual(key(a), key(b), (s["id"], v, t))
                    seen += bool(a)
                self.assertTrue(seen or s["id"] == "S07", f"{s['id']} never took a position in the test")

    def test_every_book_stays_within_its_capital(self):
        m = random_market()
        for s in REG["strategies"]:
            for t in range(500, 880, 19):
                got = rules.make(s["id"], s["variants"][0])(m, t) or []
                limit = 4 / 3 if s["id"] in ("S04", "S11") else 1.0
                self.assertLessEqual(sum(abs(w) for _, w in got), limit + 1e-9, s["id"])

    def test_trend_holds_only_coins_above_their_average(self):
        m = market({"UP": list(range(100, 300)), "DOWN": list(range(300, 100, -1))})
        got = rules.trend(20, 5)(m, 180)
        self.assertEqual([(x.symbol, w) for x, w in got], [("UP", 0.5)])

    def test_carry_is_neutral_and_needs_the_hurdle(self):
        n = 200
        m = market({"A": [1.0] * n, "B": [1.0] * n}, {"A": [1.0] * n, "B": [1.0] * n},
                   {"A": {i: 0.001 for i in range(n)}, "B": {i: 0.0001 for i in range(n)}})  # fmt: skip
        got = rules.funding_carry(0.05, 10)(m, 190)
        self.assertEqual([(x.market, x.symbol) for x, _ in got], [("spot", "A"), ("perp", "A")])
        self.assertAlmostEqual(got[0][1], 1 / 15)
        self.assertAlmostEqual(got[0][1] + got[1][1], 0.0)

    def test_pair_sells_the_rich_leg_and_closes_at_the_mean(self):
        btc = [100.0 + (i % 2) for i in range(60)] + [130.0] + [100.0] * 5
        m = market({"X": [1.0] * 66}, {"BTCUSDT": btc, "ETHUSDT": [100.0] * 66})
        rule = rules.pair_btc_eth(30)
        self.assertEqual([(x.symbol, w) for x, w in rule(m, 60)], [("BTCUSDT", -0.5), ("ETHUSDT", 0.5)])
        self.assertEqual(rule(m, 61), [])
        self.assertIsNone(rule(m, 62))

    def test_calendar_earns_only_around_the_month_end(self):
        m = market({"BTCUSDT": [100.0] * 70}, first="2019-01-01")
        r = engine.simulate(m, rules.calendar(2), "2019-01-03", "2019-03-10")
        held = [d for d, t in ((m.days[t + 2], t) for t in range(2, 60)) if rules.calendar(2)(m, t)]
        self.assertEqual(held[:4], ["2019-01-30", "2019-01-31", "2019-02-01", "2019-02-02"])
        self.assertLess(r["exposure"], 0.2)

    def test_carry_band_opens_high_closes_below_zero_and_waits_in_between(self):
        n = 200
        flat = {"BTCUSDT": [100.0] * n, "ETHUSDT": [10.0] * n}
        level = lambda i: 0.12 if i < 80 else 0.04 if i < 130 else -0.05  # noqa: E731
        m = market(flat, flat, {"BTCUSDT": {i: level(i) / 365 for i in range(n)}, "ETHUSDT": dict.fromkeys(range(n), 0.07 / 365)})  # fmt: skip
        rule = rules.carry_band(30, 0.08, 0.0, 0.25)
        got = {t: w for t in range(20, n) if (w := rule(m, t)) is not None}
        # 30 days of funding first; 16 days at 4 % and 14 at -5 % are the first mean below zero.
        self.assertEqual(list(got), [29, 143])
        self.assertEqual([(x.market, x.symbol) for x, _ in got[29]], [("spot", "BTCUSDT"), ("perp", "BTCUSDT")])
        self.assertAlmostEqual(got[29][0][1], 1 / 3)
        self.assertAlmostEqual(got[29][1][1], -1 / 3)
        self.assertEqual(got[143], [])
        self.assertIsNone(rules.carry_band(30, 0.08, 0.0, 0.25)(m, 100))  # 4 % never opens a new position

    def test_carry_band_resets_after_a_big_move_and_survives_missing_funding(self):
        n = 60
        btc = [100.0] * 40 + [124.0] * 5 + [125.0] * 15
        m = market({"BTCUSDT": btc}, {"BTCUSDT": btc[:55]}, {"BTCUSDT": {i: 0.12 / 365 for i in range(n) if i != 50}})
        rule = rules.carry_band(30, 0.08, 0.0, 0.25)
        got = {t: len(w) for t in range(29, n) if (w := rule(m, t)) is not None}
        # Opened, reset at +25 % (not at +24 %), untouched by the gap on day 50, closed when the perpetual ends.
        self.assertEqual(got, {29: 2, 45: 2, 55: 0})

    def test_carry_band_ignores_a_window_with_an_unfinished_funding_day(self):
        with tempfile.TemporaryDirectory() as folder:
            db = collect.connect(Path(folder) / "m.db")
            for i, d in enumerate(days_from(engine.EPOCH, 70)):
                for part in ("spot", "perp"):
                    db.execute("INSERT INTO bars VALUES (?,'BTCUSDT',?,1,1,1,1,1)", (part, d))
                db.execute("INSERT INTO funding VALUES ('BTCUSDT',?,0.001,?)", (d, 2 if i == 35 else 3))
            db.commit()
            db.close()
            m = engine.load(Path(folder) / "m.db", days_from(engine.EPOCH, 70)[-1])
        self.assertEqual(m.partial, {"BTCUSDT": {35}})
        fresh = lambda t: rules.carry_band(30, 0.08, 0.0, 0.25)(m, t)  # noqa: E731
        self.assertEqual([t for t in range(70) if fresh(t)], [*range(29, 35), *range(65, 70)])

    def test_fingerprint_tells_an_unfinished_funding_day_from_a_complete_one(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.db"

            def fingerprint(payments):
                db = collect.connect(path)
                db.execute("INSERT OR REPLACE INTO funding VALUES ('BTCUSDT',?,0.001,?)", (engine.EPOCH, payments))
                db.commit()
                db.close()
                return engine.load(path, engine.EPOCH).fingerprint

            self.assertNotEqual(fingerprint(2), fingerprint(3))
            self.assertEqual(fingerprint(3), fingerprint(6))  # both complete: the rules read the same data

    def test_calm_trend_selects_every_30_days_and_then_follows_the_trend(self):
        n = 240

        def path(size, drift, turn=n):
            return [100.0 * math.exp((min(i, 2 * turn - i)) * drift + size * (i % 2)) for i in range(n)]

        coins = {"CALM": path(0.01, 0.002), "FADES": path(0.01, 0.002, 185), "DOWN": path(0.01, -0.002)}
        m = market({**coins, "WILD": path(0.2, 0.01)})
        rule = rules.calm_trend(20, 3, 60, 4)
        held = lambda t: [(x.symbol, round(w, 6)) for x, w in rule(m, t)]  # noqa: E731
        self.assertEqual(held(180), [("CALM", 0.333333), ("FADES", 0.333333)])  # WILD is too wild, DOWN falls
        self.assertEqual(held(205), [("CALM", 0.333333)])
        # CALM turns wild after the selection of day 180: it stays until the next one, on day 210.
        calm = next(x for x in m.spot if x.symbol == "CALM")
        calm.close[181:] = [c * (1.5 if i % 2 else 1.0) for i, c in enumerate(calm.close[181:])]
        self.assertIn("CALM", [s for t in (208, 209) for s, _ in held(t)])
        self.assertNotIn("CALM", [s for t in (210, 211) for s, _ in held(t)])

    def test_a_trend_benchmark_uses_the_parameters_in_its_name(self):
        m = random_market()
        for name, rule in (("S01:n=50,top=10", rules.trend(50, 10)), ("S01:n=20,top=10", rules.trend(20, 10))):
            self.assertEqual(rules.benchmark(name, {})(m, 600), rule(m, 600))

    def test_vol_target_never_borrows(self):
        m = market({"BTCUSDT": [100.0 * 1.0001**i for i in range(60)]})
        self.assertEqual(rules.vol_managed(10, 0.4)(m, 50)[0][1], 1.0)


class RoundTest(unittest.TestCase):
    def setUp(self):
        self.reg = {**REG, "split": {"dev_end": "2021-12-31", "holdout_end": "2022-06-01"}, "prior_trials": 1}

    def test_noise_does_not_pass_and_one_failure_is_isolated(self):
        m = random_market()
        starts, first = rules.STARTS, round1.DEFAULT_START
        try:
            round1.DEFAULT_START, round1.STARTS = "2020-07-01", dict.fromkeys(starts, "2021-01-01")
            res = round1.run_round(m, self.reg, [0.0])
            self.assertEqual(res["trials"], 33)
            self.assertEqual([k for k, v in res["families"].items() if "error" in v], [])
            self.assertEqual([k for k, v in res["families"].items() if v["result"]["status"] == "paper"], [])
            text = round1.report(res, self.reg)
            self.assertIn("**0 of 10 families pass the gate**", text)
            broken = {**self.reg, "strategies": [dict(s) for s in self.reg["strategies"]]}
            broken["strategies"][2]["variants"] = [{"nonsense": 1}]
            res = round1.run_round(m, broken, [0.0])
            self.assertIn("error", res["families"]["S03"])
            self.assertIn("develop", res["families"]["S10"])
            self.assertFalse(any("result" in v for v in res["families"].values()))
            judge = round1.judge
            try:  # a failure while judging takes the verdicts of the others away too
                round1.judge = lambda m, s, *rest: {"status": "paper"} if s["id"] != "S08" else 1 / 0
                res = round1.run_round(m, self.reg, [0.0])
            finally:
                round1.judge = judge
            self.assertIn("error", res["families"]["S08"])
            self.assertIn("**No verdict for any family:**", round1.report(res, self.reg))
            self.assertFalse(any("result" in v for v in res["families"].values()))
        finally:
            round1.DEFAULT_START, round1.STARTS = first, starts

    def test_a_real_edge_passes(self):
        # Positive control: the gate is strict, not impossible. Funding of 0.3 % a day must get through.
        m = random_market()
        m.funding = {s: {i: 0.003 + 0.001 * math.sin(i) for i in f} for s, f in m.funding.items()}
        s = next(x for x in REG["strategies"] if x["id"] == "S04")
        starts = round1.STARTS
        try:
            round1.STARTS = {"S04": "2021-01-01"}
            dev = round1.develop(m, s, "2021-12-31")
            trials = dev["daily_sharpes"] + [0.0] * 38
            got = round1.judge(m, s, dev, trials, "2021-12-31", "2022-06-01")
        finally:
            round1.STARTS = starts
        got["gate"].pop("3 overfitting")  # the three hurdles hold the same book here, so PBO says nothing
        self.assertTrue(all(got["gate"].values()), got["gate"])

    def test_round_2_gives_numbers_and_no_verdict(self):
        starts, first = rules.STARTS, round1.DEFAULT_START
        try:
            round1.DEFAULT_START, round1.STARTS = "2020-07-01", {}
            res = round2.past(random_market(), self.reg, [0.0] * 41)
        finally:
            round1.DEFAULT_START, round1.STARTS = first, starts
        self.assertEqual((res["trials"], list(res["rules"])), (43, ["S11", "S12"]))
        for r in res["rules"].values():
            self.assertFalse({"gate", "status"} & r.keys())
        text = round2.report(res)
        self.assertIn("**No verdict.**", text)
        self.assertIn("43 trials counted", text)

    def test_walk_forward_only_uses_earlier_days(self):
        days = days_from("2019-01-01", 1096)
        rng = random.Random(1)
        noise = [rng.gauss(0, 0.001) for _ in days]
        a = [(0.01 if d < "2020-01-01" else -0.01) + e for d, e in zip(days, noise, strict=True)]
        b = [0.001 + e for e in noise]
        wf = round1.walk_forward(days, [a, b])
        self.assertEqual(wf[:366], a[365:731])  # 2020 is held with 2019's winner although it loses
        self.assertEqual(wf[366:], b[731:])

    def test_registry_matches_the_code(self):
        count = {r: sum(len(s["variants"]) for s in REG["strategies"] if s.get("round", 1) == r) for r in (1, 2)}
        self.assertEqual(count, {1: 32, 2: 2})
        trials = json.loads((DESK / "registry/experiments.json").read_text())["trials_so_far"]
        self.assertEqual(REG["prior_trials"] + sum(count.values()), trials)
        self.assertEqual(len(round2.earlier_trials()) + count[2], trials)
        for s in REG["strategies"]:
            self.assertIn(s["id"], rules.RULES)
            rules.benchmark(s["benchmark"], s["variants"][0])


if __name__ == "__main__":
    unittest.main()
