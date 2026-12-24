import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from btc_paper_trader.metrics import buy_and_hold, performance_metrics


def bars(closes):
    return [{"date": f"2026-01-{i + 1:02d}", "open": c, "high": c,
             "low": c, "close": c} for i, c in enumerate(closes)]


def result(pnls, equities, total_return_pct, max_dd=10.0):
    return {
        "starting_balance": 1000.0,
        "total_return_pct": total_return_pct,
        "max_drawdown_pct": max_dd,
        "round_trip_pnl": pnls,
        "equity_curve": [{"date": f"d{i}", "equity": e}
                         for i, e in enumerate(equities)],
        "exposure_pct": 50.0,
    }


class BuyAndHoldTest(unittest.TestCase):
    def test_return_and_final_equity(self):
        b = buy_and_hold(bars([100.0, 90.0]), 1000.0)
        self.assertEqual(b["return_pct"], -10.0)
        self.assertEqual(b["final_equity"], 900.0)

    def test_rejects_short_and_bad(self):
        with self.assertRaises(ValueError):
            buy_and_hold(bars([100.0]))
        with self.assertRaises(ValueError):
            buy_and_hold(bars([0.0, 90.0]))
        with self.assertRaises(ValueError):
            buy_and_hold(bars([100.0, 90.0]), starting_balance=-1)


class PerformanceMetricsTest(unittest.TestCase):
    def test_excess_and_verdict(self):
        m = performance_metrics(result([-10.0], [1000, 990], -1.0),
                                bars([100.0, 90.0]))
        self.assertEqual(m["excess_return_pp"], 9.0)
        self.assertTrue(m["beats_benchmark"])
        m = performance_metrics(result([-390.0], [1000, 610], -39.0),
                                bars([100.0, 90.2]))
        self.assertEqual(m["excess_return_pp"], -29.2)
        self.assertFalse(m["beats_benchmark"])

    def test_flat_curve_sharpe_is_none_not_zero(self):
        m = performance_metrics(result([], [1000, 1000, 1000], 0.0, max_dd=0.0),
                                bars([100.0, 100.0, 100.0]))
        self.assertIsNone(m["sharpe_annualised"])
        self.assertIsNone(m["sortino_annualised"])
        self.assertIsNone(m["calmar"])
        self.assertIsNone(m["expectancy_usd"])
        self.assertIsNone(m["profit_factor"])

    def test_per_trade_metrics(self):
        m = performance_metrics(
            result([30.0, -10.0, -20.0], [1000, 1030, 1020, 1000], 0.0),
            bars([100.0, 100.0, 100.0, 100.0]))
        self.assertEqual(m["expectancy_usd"], 0.0)
        self.assertEqual(m["profit_factor"], 1.0)
        self.assertEqual(m["avg_win_usd"], 30.0)
        self.assertEqual(m["avg_loss_usd"], -15.0)
        self.assertEqual(m["best_trade_usd"], 30.0)
        self.assertEqual(m["worst_trade_usd"], -20.0)

    def test_no_losses_profit_factor_none(self):
        m = performance_metrics(result([10.0], [1000, 1010], 1.0),
                                bars([100.0, 101.0]))
        self.assertIsNone(m["profit_factor"])
        self.assertIsNone(m["avg_loss_usd"])

    def test_sharpe_sign_and_calmar(self):
        up = performance_metrics(result([1.0], [1000, 1010, 1005, 1020], 2.0),
                                 bars([100.0, 101.0, 100.5, 102.0]))
        self.assertGreater(up["sharpe_annualised"], 0)
        self.assertEqual(up["calmar"], 0.2)
        down = performance_metrics(result([-1.0], [1000, 990, 995, 980], -2.0),
                                   bars([100.0, 99.0, 99.5, 98.0]))
        self.assertLess(down["sharpe_annualised"], 0)
        self.assertLess(down["sortino_annualised"], 0)

    def test_missing_keys_and_bad_equity_rejected(self):
        with self.assertRaises(ValueError):
            performance_metrics({"total_return_pct": 0.0}, bars([1.0, 2.0]))
        with self.assertRaises(ValueError):
            performance_metrics(result([], [1000, 0], -100.0),
                                bars([100.0, 50.0]))


if __name__ == "__main__":
    unittest.main()
