"""Offline tests for slippage modelling + the fee x slippage stress grid."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.backtest import backtest
from btc_paper_trader.stress import parse_bps_list, stress_grid

PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}


def bar(date, close, low=None, high=None):
    return {"date": date, "open": close,
            "high": high if high is not None else close,
            "low": low if low is not None else close, "close": close}


def winning_bars():
    # Close above breakout, then run through TP1 and TP2.
    return [
        bar("2026-01-01", 63000.0),
        bar("2026-01-02", 63500.0),               # Plan A entry at close
        bar("2026-01-03", 68500.0, high=69000.0),  # TP1 (50%)
        bar("2026-01-04", 73000.0, high=73500.0),  # TP2 (rest)
    ]


class TestSlippage(unittest.TestCase):
    def test_zero_slippage_matches_default(self):
        a = backtest(winning_bars(), PLAN)
        b = backtest(winning_bars(), PLAN, slippage_bps=0.0)
        self.assertEqual(a["final_equity"], b["final_equity"])
        self.assertEqual(b["slippage_bps"], 0.0)

    def test_slippage_only_hurts(self):
        base = backtest(winning_bars(), PLAN)
        slipped = backtest(winning_bars(), PLAN, slippage_bps=50.0)
        self.assertLess(slipped["final_equity"], base["final_equity"])
        self.assertEqual(slipped["trades"], base["trades"])

    def test_buy_fills_above_signal_sell_below(self):
        result = backtest(winning_bars(), PLAN, slippage_bps=100.0)
        # trade_log entries are (side, qty, price) tuples.
        buys = [t for t in result["trade_log"] if t[0] == "BUY"]
        sells = [t for t in result["trade_log"] if t[0] == "SELL"]
        self.assertAlmostEqual(buys[0][2], 63500.0 * 1.01)
        self.assertAlmostEqual(sells[0][2], 68000.0 * 0.99)
        self.assertAlmostEqual(sells[1][2], 72500.0 * 0.99)

    def test_invalid_costs_rejected(self):
        for kwargs in ({"fee_bps": -1}, {"slippage_bps": -0.1},
                       {"fee_bps": math.inf}, {"slippage_bps": math.nan},
                       {"slippage_bps": 10000}, {"fee_bps": True},
                       {"slippage_bps": "5"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                backtest(winning_bars(), PLAN, **kwargs)


class TestParseBpsList(unittest.TestCase):
    def test_sorted_deduped(self):
        self.assertEqual(parse_bps_list("25,0,5,5, 10"), (0.0, 5.0, 10.0, 25.0))

    def test_bad_lists_rejected(self):
        for text in ("", "  ", "5,,10", "5,abc", "-5,10", "2000",
                     "inf", "nan", None, 5):
            with self.assertRaises(ValueError, msg=repr(text)):
                parse_bps_list(text)


class TestStressGrid(unittest.TestCase):
    def test_every_cell_reported_cheapest_first(self):
        result = stress_grid(winning_bars(), PLAN,
                             fees_bps=(10, 0), slippages_bps=(25, 0, 5))
        self.assertEqual(len(result["rows"]), 6)
        self.assertEqual(result["baseline"]["fee_bps"], 0.0)
        self.assertEqual(result["baseline"]["slippage_bps"], 0.0)
        self.assertEqual(result["rows"][0], result["baseline"])

    def test_trade_count_identical_across_grid(self):
        result = stress_grid(winning_bars(), PLAN)
        self.assertEqual({r["trades"] for r in result["rows"]}, {1})

    def test_worst_and_degradation(self):
        result = stress_grid(winning_bars(), PLAN)
        worst = min(result["rows"], key=lambda r: r["total_return_pct"])
        self.assertEqual(result["worst"], worst)
        self.assertAlmostEqual(
            result["degradation_pct_points"],
            round(result["baseline"]["total_return_pct"]
                  - worst["total_return_pct"], 2))
        self.assertGreater(result["degradation_pct_points"], 0)

    def test_baseline_equals_plain_backtest(self):
        result = stress_grid(winning_bars(), PLAN, fees_bps=(0,),
                             slippages_bps=(0,))
        plain = backtest(winning_bars(), PLAN)
        self.assertEqual(result["baseline"]["final_equity"],
                         plain["final_equity"])
        self.assertEqual(result["degradation_pct_points"], 0.0)

    def test_grid_owns_cost_kwargs(self):
        for kwargs in ({"fee_bps": 5}, {"slippage_bps": 5}):
            with self.assertRaises(ValueError):
                stress_grid(winning_bars(), PLAN, **kwargs)

    def test_bad_grids_rejected(self):
        for kwargs in ({"fees_bps": ()}, {"slippages_bps": []},
                       {"fees_bps": "0,5"}, {"fees_bps": (-1,)},
                       {"slippages_bps": (5000,)}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                stress_grid(winning_bars(), PLAN, **kwargs)

    def test_kwargs_forwarded(self):
        result = stress_grid(winning_bars(), PLAN, fees_bps=(0,),
                             slippages_bps=(0,), starting_balance=2000.0)
        plain = backtest(winning_bars(), PLAN, starting_balance=2000.0)
        self.assertEqual(result["baseline"]["final_equity"],
                         plain["final_equity"])


if __name__ == "__main__":
    unittest.main()
