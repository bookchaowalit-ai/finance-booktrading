"""Tests for momentum_backtest.py (stdlib unittest, no network)."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import momentum_backtest as m

BASE = dt.date(2018, 1, 1)


def days(n, offset=0):
    return [(BASE + dt.timedelta(days=offset + i)).isoformat() for i in range(n)]


def series(prices, offset=0):
    return dict(zip(days(len(prices), offset), prices, strict=True))


class MomentumBacktestTest(unittest.TestCase):
    def test_signal_rules(self):
        closes = [100.0] * 60 + [110.0]
        self.assertTrue(m.signal(closes, 60, "sma50"))
        self.assertFalse(m.signal([100.0] * 60 + [90.0], 60, "sma50"))
        self.assertIsNone(m.signal(closes, 10, "sma50"))
        self.assertIsNone(m.signal(closes, 60, "tsmom90"))
        self.assertTrue(m.signal([1.0] * 91 + [2.0], 91, "tsmom90"))

    def test_hold_earns_from_the_trade_close(self):
        prices = [100.0 * (1.001**i) for i in range(400)]
        for lag in (0, 1, 3):
            res = m.run({"A": series(prices)}, "hold", 0.0, lag)
            total = m.equity(res["returns"])[-1]
            # Eligible at index WARMUP, traded lag closes later.
            self.assertAlmostEqual(total, prices[-1] / prices[m.WARMUP + lag], places=9)

    def test_signal_bar_never_pays_the_trade(self):
        # A jump on the bar that turns the signal on is not earned with lag 1.
        prices = [100.0] * 300 + [130.0] + [130.0] * 50
        res = m.run({"A": series(prices)}, "sma50", 0.0, lag=1)
        self.assertAlmostEqual(m.equity(res["returns"])[-1], 1.0)
        res0 = m.run({"A": series(prices)}, "sma50", 0.0, lag=0)
        self.assertAlmostEqual(m.equity(res0["returns"])[-1], 1.0)  # even lag 0 trades at that close

    def test_no_look_ahead(self):
        base = [100.0 + (i % 17) for i in range(500)]
        changed = base[:300] + [p * 3 for p in base[300:]]
        a = m.run({"A": series(base)}, "sma50", 0.0)
        b = m.run({"A": series(changed)}, "sma50", 0.0)
        cut = a["dates"].index(days(301)[-1])  # the first day the change can show
        self.assertEqual(a["returns"][:cut], b["returns"][:cut])

    def test_out_of_market_in_a_downtrend(self):
        prices = [100.0] * 250 + [100.0 * (0.99**i) for i in range(1, 200)]
        res = m.run({"A": series(prices)}, "sma50", 0.0)
        self.assertEqual(res["exposure"][-1], 0.0)
        self.assertAlmostEqual(res["returns"][-1], 0.0)

    def test_costs_reduce_returns(self):
        prices = [100.0 + 10 * ((i // 20) % 2) for i in range(600)]
        free = m.stats(m.run({"A": series(prices)}, "sma50", 0.0)["returns"])["total_return"]
        paid = m.stats(m.run({"A": series(prices)}, "sma50", 0.01)["returns"])["total_return"]
        self.assertLess(paid, free)

    def test_rebalancing_drift_is_charged(self):
        up = series([100.0 * (1.01**i) for i in range(300)])
        flat = series([100.0] * 300)
        free = m.equity(m.run({"A": up, "B": flat}, "hold", 0.0)["returns"])[-1]
        paid = m.equity(m.run({"A": up, "B": flat}, "hold", 0.01)["returns"])[-1]
        self.assertLess(paid, free * 0.99)

    def test_gap_move_lands_when_the_coin_trades_again(self):
        prices = [100.0] * 260
        s = series(prices)
        for d in days(5, offset=240):
            del s[d]
        s[days(1, offset=245)[0]] = 50.0  # reappears 50 % lower
        res = m.run({"A": s}, "hold", 0.0)
        self.assertLess(min(res["returns"]), -0.49)

    def test_no_trade_on_a_day_without_a_bar(self):
        # The signal turns off during a gap: the exit waits for the next bar, so the
        # strategy takes the gap loss like the held basket does.
        prices = [100.0 + i for i in range(300)]
        s = series(prices)
        gap = days(4, offset=280)
        for d in gap:
            del s[d]
        s[days(1, offset=284)[0]] = 40.0
        res = m.run({"A": s}, "sma50", 0.0)
        self.assertLess(min(res["returns"]), -0.5)

    def test_fee_is_charged_on_the_value_at_the_close(self):
        prices = [100.0] * 250 + [50.0] + [50.0] * 10
        free = m.run({"A": series(prices)}, "hold", 0.0)["returns"]
        paid = m.run({"A": series(prices)}, "hold", 0.01)["returns"]
        i = free.index(min(free))
        self.assertAlmostEqual(paid[i], free[i])  # no trade that day (one coin, weight 1)

    def test_calendar_days_without_any_bar_are_kept(self):
        s = series([100.0 * (1.001**i) for i in range(400)])
        del s[days(1, offset=300)[0]]
        res = m.run({"A": s}, "hold", 0.0)
        self.assertEqual(len(res["dates"]), 400 - m.WARMUP - 2)

    def test_late_coin_joins_the_basket(self):
        a = series([100.0 * (1.001**i) for i in range(500)])
        b = series([50.0] * 300, offset=200)
        res = m.run({"A": a, "B": b}, "hold", 0.0)
        self.assertEqual(len(res["returns"]), 500 - m.WARMUP - 2)

    def test_align_fills_missing_dates(self):
        res = {"dates": ["2018-01-02"], "returns": [0.1], "exposure": [1.0]}
        out = m.align(res, ["2018-01-01", "2018-01-02"])
        self.assertEqual(out["returns"], [0.0, 0.1])

    def test_ensemble_holds_the_share_of_averages_above(self):
        closes = [100.0] * 250 + [150.0] * 30  # above the 50/100/200-day averages, at its 20-day one
        self.assertAlmostEqual(m.holding_share(closes, len(closes) - 1, "ens"), 0.75)

    def test_vol_target_scales_down_and_never_up(self):
        calm = [100.0 * (1.001**i) for i in range(300)]
        self.assertAlmostEqual(m.holding_share(calm, 299, "sma50_vt"), 1.0)
        wild = [100.0 * (1.10 if i % 2 else 0.95) ** (i % 2) * (1.003**i) for i in range(300)]
        vol = m.realized_vol(wild, 299)
        self.assertGreater(vol, m.VOL_TARGET)
        self.assertAlmostEqual(m.holding_share(wild, 299, "hold_vt"), m.VOL_TARGET / vol)

    def test_vol_target_keeps_cash_when_the_signal_is_off(self):
        falling = [100.0 * (0.995**i) for i in range(300)]
        self.assertEqual(m.holding_share(falling, 299, "sma50_vt"), 0.0)

    def test_drawdown(self):
        self.assertAlmostEqual(m.max_drawdown([0.5, -0.5]), 0.5)


if __name__ == "__main__":
    unittest.main()
