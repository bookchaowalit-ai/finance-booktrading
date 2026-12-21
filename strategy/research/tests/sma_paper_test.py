"""Tests for sma_paper.py (stdlib unittest, no network)."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sma_paper as sp

DAY = 86_400_000
T0 = int(dt.datetime(2025, 1, 1, tzinfo=dt.UTC).timestamp() * 1000)


def klines(prices, start_ms=T0):
    return [
        [start_ms + i * DAY, "0", "0", "0", str(p), "0", start_ms + (i + 1) * DAY - 1] for i, p in enumerate(prices)
    ]


def fetcher(book):
    return lambda sym: book[sym]


class SmaPaperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, book, days_closed):
        now = T0 + days_closed * DAY + 1  # just after the close of bar days_closed-1
        return sp.main(["--out-dir", str(self.out), "--symbols", ",".join(book)], fetch=fetcher(book), now_ms=now)

    def test_open_bar_is_dropped(self):
        rows = klines([1.0, 2.0, 3.0])
        self.assertEqual(len(sp.closed_closes(rows, T0 + 2 * DAY + 1)), 2)

    def test_first_run_sets_the_start_and_later_runs_append(self):
        up = [100.0 * (1.002**i) for i in range(400)]
        book = {"AAATHB": klines(up), "BBBTHB": klines([50.0] * 400)}
        self.assertEqual(self.run_main(book, 300), 0)
        state = json.loads((self.out / "state.json").read_text())
        self.assertEqual(state["start"], (dt.date(2025, 1, 1) + dt.timedelta(days=299)).isoformat())
        self.assertEqual((self.out / "journal.jsonl").read_text(), "")  # no paper day yet
        self.assertEqual(self.run_main(book, 305), 0)
        rows = [json.loads(x) for x in (self.out / "journal.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 5)
        self.assertEqual(self.run_main(book, 305), 0)  # same day again: idempotent
        self.assertEqual(len((self.out / "journal.jsonl").read_text().splitlines()), 5)
        res = json.loads((self.out / "report.json").read_text())
        self.assertEqual(res["paper_days"], 5)
        self.assertTrue(res["signals_today"]["AAATHB"])
        self.assertFalse(res["signals_today"]["BBBTHB"])
        self.assertEqual(res["data_changed"], [])
        self.assertIn("sized", res)
        self.assertIn("volatility sizing", (self.out / "report.md").read_text())

    def test_revised_bars_are_flagged(self):
        up = [100.0 * (1.002**i) for i in range(400)]
        book = {"AAATHB": klines(up)}
        self.run_main(book, 300)
        self.run_main(book, 305)
        revised = [*up[:302], up[302] * 1.5, *up[303:]]
        self.assertEqual(self.run_main({"AAATHB": klines(revised)}, 306), 0)
        res = json.loads((self.out / "report.json").read_text())
        self.assertTrue(res["data_changed"])
        self.assertIn("Data changed", (self.out / "report.md").read_text())

    def test_stale_data_fails(self):
        book = {"AAATHB": klines([100.0] * 300)}
        now = T0 + 310 * DAY
        self.assertEqual(
            sp.main(["--out-dir", str(self.out), "--symbols", "AAATHB"], fetch=fetcher(book), now_ms=now), 1
        )

    def test_fetch_error_fails(self):
        def broken(sym):
            raise OSError("network down")

        self.assertEqual(sp.main(["--out-dir", str(self.out), "--symbols", "AAATHB"], fetch=broken, now_ms=T0), 1)

    def test_review_due_after_review_days(self):
        book = {"AAATHB": klines([100.0 * (1.001**i) for i in range(400)])}
        self.run_main(book, 250)
        self.run_main(book, 250 + sp.REVIEW_DAYS + 1)
        self.assertIn("Review due", (self.out / "report.md").read_text())


if __name__ == "__main__":
    unittest.main()
