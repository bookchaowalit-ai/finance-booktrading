"""Stdlib unittest suite of the long-run desk. Made-up data only, no network."""

from __future__ import annotations

import ast
import contextlib
import datetime as dt
import io
import json
import math
import random
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

DESK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DESK), str(DESK.parent)]

import lr_calibrate as cal  # noqa: E402
import lr_data as data  # noqa: E402
import lr_engine as eng  # noqa: E402
import lr_forward as fwd  # noqa: E402
import lr_risk as risk  # noqa: E402
import lr_round as rnd  # noqa: E402
import lr_stats as st  # noqa: E402

REG = json.loads((DESK / "registry/strategies.json").read_text())
STRATEGIES = REG["strategies"]


def months_from(first: str, n: int) -> list[str]:
    y, m = int(first[:4]), int(first[5:]) - 1
    return [f"{y + (m + k) // 12}-{(m + k) % 12 + 1:02d}" for k in range(n)]


def world(n: int = 240, first: str = "2000-01", seed: int = 1, drift: float = 0.0003) -> data.World:
    """Random world: 20 trading days a month, the month compounds from its days."""
    rng = random.Random(seed)
    bill = 0.0001
    days = [[(rng.gauss(drift + bill, 0.01), bill) for _ in range(20)] for _ in range(n)]
    mkt = [math.prod(1 + a for a, _ in d) - 1 for d in days]
    series = {"BILL": [(1 + bill) ** 20 - 1] * n, "MKT": mkt}
    names = ["DEVX", "EM", "BOND", *data.STYLE, *(f"IND_{k:02d}" for k in range(30))]
    for k in names:
        series[k] = [0.7 * m + rng.gauss(0.002, 0.03) for m in mkt]
    return data.World(months_from(first, n), series, days)


def flat(n: int, **returns: float) -> data.World:
    """Every month the same: MKT=0.01 and so on; one-day months."""
    series = {"BILL": [0.0] * n, **{k: [v] * n for k, v in returns.items()}}
    return data.World(months_from("2005-01", n), series, [[(returns.get("MKT", 0.0), 0.0)]] * n)


def french(rows: list[tuple[str, str]], header: str = "Mkt-RF,SMB,HML,RF") -> str:
    return (
        "text\n\n,"
        + header
        + "\n"
        + "\n".join(f"{d},{v}" for d, v in rows)
        + "\n\n Annual\n,"
        + header
        + "\n2000, 9,9,9,9\n"
    )


class DataTest(unittest.TestCase):
    def test_section_reads_the_table_asked_for(self):
        text = french([("200001", " 1.50, -99.99, 2, 0.1"), ("200002", "-2.00, 1, -999, 0.2")])
        text += "\n  Second table\n,A,B\n200001, 3, 4\n"
        months, tab = data.section(text, 0)
        self.assertEqual(months, ["2000-01", "2000-02"])
        self.assertEqual(tab["Mkt-RF"], [0.015, -0.02])
        self.assertEqual((tab["SMB"][0], tab["HML"][1]), (None, None))
        self.assertEqual(data.section(text, 1)[1], {"A": [0.03], "B": [0.04]})
        with self.assertRaises(ValueError):
            data.section(text, 2)

    def test_rates_and_baht(self):
        h15 = '"Series","x","y"\n"Time Period","RIFLGFCY10_N.B","B_N.B"\n1962-01-02,4.06,ND\n1962-01-03,,\n'
        self.assertEqual(data.parse_h15(h15), {"1962-01-02": {"RIFLGFCY10": 4.06}})
        page = '<tr><th id="a"> 3-JAN-00</th>\n<td headers="b">  37.2300</td></tr><tr><th>4-JAN-00</th><td>ND</td></tr>'
        self.assertEqual(data.parse_h10(page), {"2000-01-03": 37.23})
        self.assertEqual(data.month_end({"2000-01-31": 2.0, "2000-01-03": 1.0}), {"2000-01": 2.0})

    def test_bond_return(self):
        # Unchanged yield: one month of interest. One point more yield: about the duration (7.4) in loss.
        self.assertAlmostEqual(data.par_bond_return(0.06, 0.06), 1.03 ** (1 / 6) - 1, places=9)
        self.assertAlmostEqual(data.par_bond_return(0.06, 0.07), 0.005 - 0.0708, delta=0.002)
        self.assertGreater(data.par_bond_return(0.06, 0.05), 0.07)

    def test_quality_check_finds_each_fault(self):
        def failed(w):
            w.firms = {k: [9.0] for k in w.industries}
            return {r["check"][:20] for r in data.check(w) if not r["ok"]}

        self.assertEqual({x for x in failed(world()) if "Treasury" not in x}, set())
        w = world()
        w.series["DEVX"][5] = None
        self.assertIn("no hole inside a series"[:20], failed(w))
        w = world()
        w.series["DEVX"][-1] = None
        self.assertIn("every series reaches the last month"[:20], failed(w))
        w = world()
        w.days[9] = []
        self.assertIn("at least 15 trading days"[:20], failed(w))
        w = world()
        w.series["MKT"][7] += 0.006
        self.assertIn("daily market returns"[:20], failed(w))
        w = world()
        w.months[3] = w.months[2]
        self.assertIn("calendar has no missing"[:20], failed(w))

    def test_vintage_is_kept_once_and_revisions_are_counted(self):
        def blob(text):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("a.csv", text)
            return buf.getvalue()

        def source(text, baht="37.0"):
            h15 = '"Time Period","RIFLGFCY10_N.B"\n2000-01-03,6.0\n'
            page = f"<th>3-JAN-00</th><td>{baht}</td>"
            return lambda url: h15.encode() if "H15" in url else page.encode() if "h10" in url else blob(text)

        one, two = french([("200001", "1,1,1,1")]), french([("200001", "2,1,1,1")])
        good, bad = world(), world()
        for w in (good, bad):
            w.firms = {k: [9.0] for k in w.industries}
        bad.series["DEVX"][5] = None
        with tempfile.TemporaryDirectory() as d, mock.patch.object(data, "load", return_value=good) as loaded:
            store = Path(d)
            a = data.fetch(store, source(one), "2026-01-01")
            self.assertEqual(data.fetch(store, source(one), "2026-01-02"), a)
            b = data.fetch(store, source(two), "2026-01-03")
            c = data.fetch(store, source(two, "38.0"), "2026-01-04")  # a changed rate counts too
            self.assertEqual(data.vintages(store), [a, b, c])
            # A file that is broken or fails a check is never kept, so the next good one has nothing to trip over.
            loaded.return_value = bad
            with self.assertRaisesRegex(ValueError, "no hole"):
                data.fetch(store, source(two, "39.0"), "2026-01-05")
            loaded.side_effect = KeyError("column gone")
            with self.assertRaises(KeyError):
                data.fetch(store, source(two, "40.0"), "2026-01-06")
            self.assertEqual(data.vintages(store), [a, b, c])
            self.assertEqual(len(list((store / "vintages").iterdir())), 3)  # and nothing half done is left

            def twin(folder: Path):  # another run keeps the same files while this one is still checking them
                shutil.copytree(folder, store / "vintages" / folder.name)
                return good

            loaded.side_effect = twin
            d4 = data.fetch(store, source(two, "41.0"), "2026-01-07")
            self.assertEqual(data.vintages(store), [a, b, c, d4])
            self.assertEqual(len(list((store / "vintages").iterdir())), 4)
        u, w = world(12), world(12)
        w.series["MKT"][3] += 0.001
        got = data.revisions(u, w)
        self.assertEqual((got["changed"], got["where"]), (1, "MKT 2000-04"))

    def test_nothing_runs_without_good_data(self):
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(data, "http_get", side_effect=AssertionError("network")),
        ):
            store = Path(d)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(fwd.main(["--offline", "--store", d]), 1)
            tools = (rnd.main, cal.main, risk.main)
            for tool in tools:
                with self.assertRaisesRegex(SystemExit, "no data"):
                    tool(["--store", d, "--out", d])
            (store / "vintages/x").mkdir(parents=True)
            (store / "vintages/x/meta.json").write_text('{"fetched_at": "2026"}')
            w = world()
            w.firms = {k: [9.0] for k in w.industries}
            w.days[9] = w.days[9][:14]
            with mock.patch.object(data, "load", return_value=w):
                for tool in tools:
                    with self.assertRaisesRegex(SystemExit, "15 trading days"):
                        tool(["--store", d, "--out", d])
            self.assertFalse(list(store.glob("*.json")))

    def test_only_public_https(self):
        with self.assertRaises(ValueError):
            data.http_get("file:///etc/hosts")


class LookAheadTest(unittest.TestCase):
    """What a rule wants at the end of month i may not depend on anything after month i."""

    def leaks(self, rule, w, i) -> bool:
        other = world(len(w.months), seed=99)
        changed = data.World(
            w.months,
            {k: v[: i + 1] + other.series[k][i + 1 :] for k, v in w.series.items()},
            w.days[: i + 1] + other.days[i + 1 :],
        )
        full = rule(w, i)
        return rule(changed, i) != full or rule(w.cut(i), i) != full

    def test_every_registered_variant(self):
        w = world()
        for s in STRATEGIES:
            for v in s["variants"]:
                if s["key"] != "tom":
                    rule = eng.rule_of(s["key"], v)
                    for i in range(40, 239, 7):
                        self.assertFalse(self.leaks(rule, w, i), f"{s['id']} {v} month {i}")

    def test_a_peeking_rule_is_caught(self):
        def peek(w, i):
            return {"MKT": 1.0} if i + 1 < len(w.months) and w.series["MKT"][i + 1] > 0 else {}

        w = world()
        self.assertTrue(any(self.leaks(peek, w, i) for i in range(40, 239, 7)))

    def test_simulation_up_to_a_month_ignores_later_months(self):
        w = world()
        for s in STRATEGIES:
            a = eng.run(w, s["key"], s["variants"][0], 40, 200)["returns"]
            b = eng.run(w.cut(200), s["key"], s["variants"][0], 40, 200)["returns"]
            self.assertEqual(a, b, s["id"])

    def test_weights_are_applied_one_month_later(self):
        w = flat(4, MKT=0.0)
        w.series["MKT"] = [0.0, 0.5, 0.0, 0.0]
        rule = lambda x, i: {"MKT": 1.0} if x.series["MKT"][i] > 0 else {}  # noqa: E731
        got = eng.simulate(w, rule, 1, 3)["returns"]
        self.assertEqual(got[0], 0.0)  # the +50 % month was missed
        self.assertLess(got[1], 0.0)  # bought afterwards, at a cost


class RuleTest(unittest.TestCase):
    def test_rules_by_hand(self):
        w = flat(6, MKT=0.01, DEVX=0.02, BOND=0.005)
        self.assertEqual(eng.sma(3)(w, 5), {"MKT": 1.0})
        self.assertEqual(eng.sma(3)(w, 1), {})
        self.assertAlmostEqual(eng.growth(w, "MKT", 5, 3), 1.01**3)
        self.assertAlmostEqual(eng.growth(w, "MKT", 2, 3), 1.01**3)
        self.assertIsNone(eng.growth(w, "MKT", 1, 3))
        self.assertEqual(eng.dual(3)(w, 5), {"DEVX": 1.0})
        w = flat(6, MKT=-0.01, DEVX=0.02, BOND=0.005)
        self.assertEqual(eng.sma(3)(w, 5), {})
        self.assertEqual(eng.tsmom(3)(w, 5), {})
        self.assertEqual(eng.dual(3)(w, 5), {"BOND": 1.0})

    def test_industries_and_volatility(self):
        w = world()
        got = eng.indmom(6)(w, 100)
        self.assertEqual(len(got), 6)
        self.assertAlmostEqual(sum(got.values()), 1.0)
        worst = min(eng.growth(w, k, 100, 6) for k in got)
        self.assertTrue(all(eng.growth(w, k, 100, 6) <= worst for k in w.industries if k not in got))
        mix = eng.invvol(36)(w, 100)
        self.assertAlmostEqual(sum(mix.values()), 1.0)
        self.assertAlmostEqual(
            mix["MKT"] * eng.trailing_vol(w, "MKT", 100, 36), mix["BOND"] * eng.trailing_vol(w, "BOND", 100, 36)
        )
        rv = eng.realised_vol(w)
        self.assertAlmostEqual(eng.median_so_far(w)[80], sorted(rv[:81])[40])

    def test_weights_never_short_nor_leveraged(self):
        w = world()
        for s in STRATEGIES:
            for v in s["variants"]:
                if s["key"] != "tom":
                    for i in range(40, 240, 5):
                        x = eng.rule_of(s["key"], v)(w, i)
                        self.assertTrue(all(a >= 0 for a in x.values()) and sum(x.values()) <= 1 + 1e-9, s["id"])

    def test_calendar(self):
        w = world(36)
        held = [w.months[i + 1][5:] for i in range(35) if eng.halloween()(w, i)]
        self.assertEqual(set(held), {"11", "12", "01", "02", "03", "04"})


class EngineTest(unittest.TestCase):
    def test_costs_and_fees_by_hand(self):
        w = flat(3, MKT=0.02)
        got = eng.simulate(w, eng.always({"MKT": 1.0}), 1, 2)
        r = 0.02 - 0.0005 / 12
        self.assertAlmostEqual(got["returns"][0], 0.999 * (1 + r) - 1, places=12)  # 0.10 % in 2005
        self.assertAlmostEqual(got["returns"][1], r, places=12)  # held, so no trade
        self.assertAlmostEqual(
            eng.simulate(w, eng.always({"MKT": 1.0}), 1, 1, cost_mult=2.0)["returns"][0],
            0.998 * (1.02 - 2 * 0.0005 / 12) - 1,
        )

    def test_drift_is_traded_back(self):
        w = flat(3, MKT=0.10, BOND=0.0)
        got = eng.simulate(w, eng.always({"MKT": 0.5, "BOND": 0.5}), 1, 2)
        m, b = 0.5 * (1.1 - 0.0005 / 12), 0.5 * (1 - 0.001 / 12)
        drift = abs(m / (m + b) - 0.5) + abs(b / (m + b) - 0.5)
        self.assertAlmostEqual(got["turnover"], (1.0 + drift) / 2 * 12)

    def test_turnover_inside_style_portfolios(self):
        w = flat(3, MOM_big=0.0, MOM_small=0.0, VALUE_small=0.0)
        big = eng.simulate(w, eng.always({"MOM_big": 1.0}), 1, 2)
        self.assertAlmostEqual(big["returns"][1], (1 - 2 * 0.345 * 0.001) * (1 - 0.003 / 12) - 1)
        small = eng.simulate(w, eng.always({"MOM_small": 1.0}), 1, 2)
        self.assertAlmostEqual(small["cost"], 2 * big["cost"])

    def test_cost_of_each_era_and_missing_data(self):
        self.assertEqual(
            [eng.one_way(m) for m in ("1975-12", "1976-01", "1991-01", "2001-01")], [0.01, 0.006, 0.0035, 0.001]
        )
        w = flat(3, MKT=0.0, DEVX=0.0)
        w.series["DEVX"][1] = None
        with self.assertRaises(ValueError):
            eng.simulate(w, eng.always({"DEVX": 1.0}), 1, 2)

    def test_turn_of_the_month(self):
        w = flat(2, MKT=0.0)
        w.days = [[(0.01 * (j + 1), 0.0) for j in range(10)]] * 2
        fee = 1 - 0.0005 / 12 * 0.4
        w.days = [w.days[0]] * 3
        w.months = months_from("2005-01", 3)
        # The first month buys, sells and buys again; after that one sale and one purchase a month.
        for lag, days, trades in ((0, (1, 2, 3, 10), (3, 2)), (1, (1, 2, 3, 4), (2, 2))):
            got = eng.simulate_tom(w, 1, 2, lag=lag)["returns"]
            for r, k in zip(got, trades, strict=True):
                self.assertAlmostEqual(r, math.prod(1 + 0.01 * d for d in days) * (1 - 0.001 * k) * fee - 1)


class StatsTest(unittest.TestCase):
    def test_alpha_matches_known_line_and_ols_error(self):
        rng = random.Random(3)
        x = [rng.gauss(0.005, 0.04) for _ in range(900)]
        y = [0.002 + 0.8 * v + rng.gauss(0, 0.01) for v in x]
        got = st.alpha(y, x)
        self.assertAlmostEqual(got["beta"], 0.8, delta=0.03)
        self.assertAlmostEqual(got["alpha"], 0.024, delta=0.01)
        self.assertAlmostEqual(got["t"], 0.002 / (0.01 / 30), delta=2.0)
        self.assertAlmostEqual(st.alpha(y, x, 0)["t"] / got["t"], 1.0, delta=0.2)
        # The same shocks repeated for a year are not twelve times the evidence.
        slow = [
            0.8 * v + e
            for v, e in zip(x, [z for z in (rng.gauss(0.001, 0.01) for _ in range(75)) for _ in range(12)], strict=True)
        ]
        self.assertGreater(abs(st.alpha(slow, x, 0)["t"]), 1.8 * abs(st.alpha(slow, x, 12)["t"]))

    def test_performance_numbers(self):
        self.assertEqual(st.drawdown([0.1, -0.5, 0.2, 0.0])[1], 3)
        self.assertAlmostEqual(st.drawdown([0.1, -0.5, 0.2])[0], 0.5)
        self.assertAlmostEqual(
            st.summary([0.01] * 12 + [0.02] * 12, [0.0] * 24)["cagr"], (1.01**12 * 1.02**12) ** 0.5 - 1
        )
        self.assertEqual(st.sharpe([0.01] * 9), 0.0)
        self.assertEqual(st.blocks_won([0.02, 0.01] * 120, [0.02, -0.01] * 120), (2, 2))

    def test_var_tests(self):
        self.assertAlmostEqual(st.chi2_1_sf(3.841), 0.05, places=3)
        self.assertAlmostEqual(st.kupiec(10, 1000, 0.01), 1.0)
        self.assertLess(st.kupiec(25, 1000, 0.01), 0.001)
        spread, bunched = [k % 50 == 0 for k in range(1000)], [k < 20 for k in range(1000)]
        self.assertGreater(st.christoffersen(spread), 0.2)
        self.assertLess(st.christoffersen(bunched), 1e-6)
        # The quantile loss is smallest at the true quantile.
        rng = random.Random(5)
        x = [rng.gauss(0, 1) for _ in range(40000)]
        loss = {v: sum(st.quantile_loss(r, v, 0.05) for r in x) for v in (1.2, 1.645, 2.1)}
        self.assertEqual(min(loss, key=loss.get), 1.645)


class RiskTest(unittest.TestCase):
    def test_forecast_uses_earlier_days_only(self):
        rng = random.Random(2)
        x = [rng.gauss(0, 0.01) for _ in range(700)]
        y = x[:650] + [9 * v for v in x[650:]]
        a, b = list(risk.forecasts(x)), list(risk.forecasts(y))
        self.assertEqual(a[:151], b[:151])
        self.assertNotEqual(a[151], b[151])

    def test_breach_rates_on_normal_days(self):
        w = world(300, first="1930-01")
        got = risk.validate(w)
        for r in got["models"]:
            self.assertAlmostEqual(r["breach_rate"], r["expected_rate"], delta=0.012, msg=r["model"])


class GateTest(unittest.TestCase):
    def verdict(self, edge):
        s = {**STRATEGIES[6], "start": "2004-01", "split": "2030-12"}
        w = world(720, seed=4, drift=0.0)
        t = rnd.trial(w, s)
        # Strategy = benchmark plus a small independent noise, so that the known edge is all there is.
        rng = random.Random(1)
        for k in ("full", "double", "late"):
            t[k] = {"returns": [r + edge / 12 + rng.gauss(0, 0.004) for r in t["bench"]["returns"]]}
        return rnd.judge(t)

    def test_edge_is_added_before_the_variant_is_chosen(self):
        s, w, cache = {**STRATEGIES[0], "start": "2004-01", "split": "2010-12"}, world(), {}
        a, b = rnd.trial(w, s, 0.0, cache), rnd.trial(w, s, 0.12, cache)
        self.assertAlmostEqual(b["dev_ex"][1][5] - a["dev_ex"][1][5], 0.01)
        self.assertEqual(rnd.trial(w, s, 0.12), b)

    def test_walk_forward_pays_for_the_switch(self):
        s = {**STRATEGIES[0], "start": "2002-01"}
        got = rnd.walk_forward(world(), s)
        self.assertEqual(got["from"], "2012-01")

    def test_edge_passes_and_nothing_fails(self):
        self.assertEqual(self.verdict(0.03)["status"], "candidate")
        got = self.verdict(-0.01)
        self.assertEqual(got["status"], "rejected")
        self.assertIn("evidence", got["failed"])

    def test_null_world_has_no_style_or_industry_edge(self):
        w = cal.neutral(world())
        means = [sum(w.series[k]) for k in w.industries]
        self.assertAlmostEqual(max(means), min(means))
        ex = st.excess(w.series["LOWVAR"], w.series["BILL"])
        self.assertAlmostEqual(st.alpha(ex, st.excess(w.series["MKT"], w.series["BILL"]))["alpha"], 0.0)

    def test_shuffle_keeps_months_whole(self):
        w = world(840, first="1958-01")
        s = cal.shuffled(w, 1)
        pairs = set(zip(w.series["MKT"], w.series["LOWVAR"], strict=True))
        self.assertEqual(set(zip(s.series["MKT"], s.series["LOWVAR"], strict=True)), pairs)
        self.assertNotEqual(s.series["MKT"], w.series["MKT"])
        for i in range(0, 840, 50):
            self.assertAlmostEqual(math.prod(1 + a for a, _ in s.days[i]) - 1, s.series["MKT"][i])
        cut = w.index["1962-02"]
        self.assertEqual(set(s.series["MKT"][:cut]), set(w.series["MKT"][:cut]))


BOOKS = [
    {"id": s["id"], "name": s["name"], "key": s["key"], "variant": s["variants"][0], "benchmark": s["benchmark"],
     "verdict": "rejected", "alpha": 0.01, "noise": 0.05, "worst_5pct": 0.5}
    for s in STRATEGIES
]  # fmt: skip


class ForwardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "journal.jsonl"
        self.addCleanup(self.dir.cleanup)
        self.w = world(323)  # 2000-01 to 2026-11

    def at(self, *when):
        return dt.datetime(*when, tzinfo=dt.UTC)

    def test_only_the_next_month_once_and_late_in_the_month(self):
        w = self.w.cut(self.w.index["2026-10"])
        self.assertIsNone(fwd.decide(self.path, w, BOOKS, self.at(2026, 12, 19)))
        got = fwd.decide(self.path, w, BOOKS, self.at(2026, 12, 25))
        self.assertEqual((got["month"], got["data_through"]), ("2027-01", "2026-10"))
        self.assertIsNone(fwd.decide(self.path, w, BOOKS, self.at(2026, 12, 28)))
        self.assertEqual(got["weights"]["L07"], {"MKT": 1.0})
        with self.assertRaises(ValueError):
            fwd.decide(self.path, w, BOOKS, self.at(2027, 2, 25))

    def test_a_changed_entry_is_found(self):
        for k in range(3):
            fwd.append(self.path, {"kind": "x", "k": k})
        self.assertEqual(len(fwd.read(self.path)), 3)
        lines = self.path.read_text().splitlines()
        self.path.write_text("\n".join([lines[0], lines[1].replace('"k": 1', '"k": 7'), lines[2]]) + "\n")
        with self.assertRaises(ValueError):
            fwd.read(self.path)
        self.path.write_text(lines[1] + "\n")
        with self.assertRaises(ValueError):
            fwd.append(self.path, {"kind": "x"})

    def test_a_lost_tail_or_file_is_found(self):
        for k in range(3):
            fwd.append(self.path, {"kind": "x", "k": k})
        self.path.write_text("".join(self.path.read_text().splitlines(keepends=True)[:2]))
        with self.assertRaises(ValueError):
            fwd.read(self.path)
        self.path.unlink()
        with self.assertRaises(ValueError):
            fwd.read(self.path)

    def test_newer_data_than_planned_is_not_used(self):
        fwd.decide(self.path, self.w, BOOKS, self.at(2026, 12, 25))  # November is already in the file
        got = fwd.read(self.path)[0]
        self.assertEqual((got["month"], got["data_through"]), ("2027-01", "2026-10"))

    def test_scores_follow_the_recorded_weights(self):
        w = self.w
        for y, m in ((2026, 7), (2026, 8), (2026, 10)):  # September's run was missed: October keeps September's weights
            month = data.World.cut(w, w.index[f"{y}-{m - 2:02d}"])
            self.assertIsNotNone(fwd.decide(self.path, month, BOOKS, self.at(y, m, 21)))
        rows = [r for r in fwd.read(self.path) if r["kind"] == "decision"]
        self.assertEqual([r["month"] for r in rows], ["2026-08", "2026-09", "2026-11"])
        a = w.index["2026-08"]
        self.assertEqual(fwd.record_scores(self.path, w.cut(a - 1), BOOKS), [])
        # Published one or two months at a time, the scores equal one simulation from start to end.
        self.assertEqual(fwd.record_scores(self.path, w.cut(a), BOOKS), ["2026-08"])
        self.assertEqual(fwd.record_scores(self.path, w, BOOKS), ["2026-09", "2026-10", "2026-11"])
        scored = [r for r in fwd.read(self.path) if r["kind"] == "score"]
        for b in BOOKS:
            plan = {r["month"]: r["weights"][b["id"]] for r in rows}
            plan["2026-10"] = plan["2026-09"]
            if b["key"] == "tom":
                want = eng.simulate_tom(w, a, a + 3)["returns"]
            else:
                want = eng.simulate(w, lambda _, i, p=plan: p[w.months[i + 1]], a, a + 3)["returns"]
            for x, y in zip(want, scored, strict=True):
                self.assertAlmostEqual(x, y["returns"][b["id"]][0], places=14, msg=b["id"])
        old = fwd.read(self.path)
        w.series["MKT"][a + 1] += 0.05  # a later revision does not change what was written down
        self.assertEqual(fwd.record_scores(self.path, w, BOOKS), [])
        self.assertEqual(fwd.read(self.path), old)
        text = fwd.report(w, fwd.read(self.path), BOOKS)
        self.assertIn("scored: 4", text)

    def test_month_arithmetic(self):
        self.assertEqual(fwd.next_month(dt.date(2026, 12, 25)), "2027-01")
        self.assertEqual(fwd.next_month(dt.date(2027, 1, 31)), "2027-02")
        self.assertEqual(fwd.months_between("2026-10", "2027-01"), 3)
        self.assertEqual(fwd.years_to_tell(0.0, 0.1), math.inf)
        self.assertAlmostEqual(fwd.years_to_tell(0.02, 0.05), 25.0)


class RegistryTest(unittest.TestCase):
    def test_strategies_are_complete_and_runnable(self):
        self.assertEqual(sum(len(s["variants"]) for s in STRATEGIES), 21)
        self.assertEqual(len({s["id"] for s in STRATEGIES}), len(STRATEGIES))
        w = world()
        for s in STRATEGIES:
            for k in ("rule", "mechanism", "falsified_if", "paper"):
                self.assertTrue(s[k], s["id"])
            self.assertIn(s["status"], REG["statuses"])
            self.assertLess(s["start"], s["split"])
            self.assertAlmostEqual(sum(eng.benchmark_of(s["benchmark"], w)(w, 0).values()), 1.0)

    def test_books_and_experiments_agree_with_the_verdicts(self):
        books = json.loads((DESK / "registry/books.json").read_text())["books"]
        log = json.loads((DESK / "registry/experiments.json").read_text())
        rows = {e["id"]: e for e in log["experiments"]}
        self.assertEqual(log["trials_so_far"], sum(e["variants"] for e in rows.values() if "chosen" in e))
        for s, b in zip(STRATEGIES, books, strict=True):  # failed families are followed and logged too
            e = rows[s["evidence"]]
            self.assertEqual((b["experiment"], b["key"], b["benchmark"]), (e["id"], s["key"], s["benchmark"]))
            self.assertEqual({b["verdict"], e["result"], s["status"]}, {s["status"]})
            self.assertEqual(b["variant"], e["chosen"])
            self.assertIn(b["variant"], s["variants"])

    def test_no_order_and_only_known_hosts(self):
        hosts = set()
        for p in DESK.glob("lr_*.py"):
            text = p.read_text()
            hosts |= set(re.findall(r"https?://([^/\"{]+)", text))
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
                    self.assertFalse(
                        {n.split(".")[0] for n in names} & {"socket", "requests", "ccxt", "subprocess"}, p.name
                    )
            self.assertNotRegex(text.lower(), r"api_?key|secret|place_order|create_order|method=\"post\"")
        self.assertEqual(hosts, {"mba.tuck.dartmouth.edu", "www.federalreserve.gov"})


if __name__ == "__main__":
    unittest.main()
