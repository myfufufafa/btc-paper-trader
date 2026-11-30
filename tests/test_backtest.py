"""Tests for the backtester (synthetic bars, no network)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.backtest import backtest

PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}


def bar(date, o, h, l, c):
    return {"date": date, "open": o, "high": h, "low": l, "close": c}


class TestBacktest(unittest.TestCase):
    def test_flat_market_no_trades(self):
        bars = [bar(f"2026-11-{d:02d}", 60000, 60500, 59500, 60000)
                for d in range(1, 11)]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["final_equity"], 1000.0)

    def test_plan_a_winner(self):
        # Day 1 close above breakout -> enter at day 2 close, TP1 then TP2.
        bars = [
            bar("2026-11-01", 60000, 63500, 59500, 63000),  # close > breakout
            bar("2026-11-02", 63000, 64000, 62500, 63500),  # enter @ close
            bar("2026-11-03", 63500, 68500, 63000, 68000),  # TP1 hit
            bar("2026-11-04", 68000, 73000, 67500, 72500),  # TP2 hit
        ]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        # qty 0.007 @ 63500; TP1 0.0035 @ 68000 (+15.75); TP2 0.0035 @ 72500 (+31.50)
        self.assertAlmostEqual(res["final_equity"], 1047.25, places=1)

    def test_sl_hit_is_a_loss(self):
        bars = [
            bar("2026-11-01", 60000, 63500, 59500, 63000),
            bar("2026-11-02", 63000, 64000, 62500, 63500),  # enter
            bar("2026-11-03", 63500, 64000, 57500, 59000),  # low < SL 58000
            bar("2026-11-04", 59000, 60000, 58500, 59500),
        ]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 0)
        self.assertLess(res["final_equity"], 1000.0)

    def test_plan_b_dip_entry(self):
        bars = [
            bar("2026-11-01", 60000, 61000, 59500, 60000),
            bar("2026-11-02", 60000, 60500, 57800, 59000),  # low in dip zone
            bar("2026-11-03", 59000, 63000, 58500, 62500),  # TP1 hit
            bar("2026-11-04", 62500, 65500, 62000, 65000),  # TP2 hit
        ]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        # qty 0.008 @ 58000; TP1 0.004 @ 62550 (+18.20); TP2 0.004 @ 65000 (+28.00)
        self.assertAlmostEqual(res["final_equity"], 1046.20, places=1)

    def test_sl_beats_tp_in_same_bar(self):
        # Bar hits both SL and TP1: scored as SL (conservative ordering).
        bars = [
            bar("2026-11-01", 60000, 63500, 59500, 63000),
            bar("2026-11-02", 63000, 64000, 62500, 63500),  # enter
            bar("2026-11-03", 63500, 68500, 57500, 60000),  # low<SL, high>TP1
            bar("2026-11-04", 60000, 61000, 59500, 60500),
        ]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 0)

    def test_open_position_closed_at_end(self):
        bars = [
            bar("2026-11-01", 60000, 63500, 59500, 63000),
            bar("2026-11-02", 63000, 64000, 62500, 63500),  # enter
            bar("2026-11-03", 63500, 64500, 63000, 64000),  # still open
        ]
        res = backtest(bars, PLAN)
        self.assertEqual(res["trades"], 1)  # forced close at last close
        self.assertAlmostEqual(res["final_equity"], 1003.5, places=1)

    def test_invalid_bar_rejected(self):
        bars = [bar("2026-11-01", 60000, 63500, 59500, 63000),
                {"date": "2026-11-02", "open": 63000, "high": 62000,
                 "low": 62500, "close": 63500}]  # high < low
        with self.assertRaises(ValueError):
            backtest(bars, PLAN)

    def test_too_few_bars_rejected(self):
        with self.assertRaises(ValueError):
            backtest([bar("2026-11-01", 60000, 61000, 59500, 60000)], PLAN)

    def test_equity_curve_length(self):
        bars = [bar(f"2026-11-{d:02d}", 60000, 60500, 59500, 60000)
                for d in range(1, 6)]
        res = backtest(bars, PLAN)
        self.assertEqual(len(res["equity_curve"]), 5)

    def test_trend_filter_blocks_plan_a_below_ma(self):
        # Steadily falling closes, every one above the breakout level:
        # without a filter Plan A fires; with MA-3 it never does.
        bars = [
            bar("2026-11-01", 70000, 70500, 69500, 70000),
            bar("2026-11-02", 69000, 69500, 68500, 69000),
            bar("2026-11-03", 68000, 68500, 67500, 68000),
            bar("2026-11-04", 66000, 66500, 65500, 66000),
            bar("2026-11-05", 66000, 66500, 65500, 66000),
        ]
        res = backtest(bars, PLAN, trend_ma_window=3)
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["plan_a_blocked_by_trend"], 4)
        res_nofilter = backtest(bars, PLAN)
        # No filter: TP1 at bar 3, breakeven SL at bar 4, re-entry at bar 5.
        self.assertEqual(res_nofilter["trades"], 2)
        self.assertEqual(res_nofilter["plan_a_blocked_by_trend"], 0)
        self.assertIsNone(res_nofilter["trend_ma_window"])

    def test_trend_filter_allows_plan_a_above_ma(self):
        bars = [
            bar("2026-11-01", 60000, 60500, 59500, 60000),
            bar("2026-11-02", 61000, 61500, 60500, 61000),
            bar("2026-11-03", 62000, 62500, 61500, 62000),
            bar("2026-11-04", 63000, 63500, 62500, 63000),  # close > breakout
            bar("2026-11-05", 64000, 64500, 63500, 64000),  # enter @ close
            bar("2026-11-06", 68000, 68500, 67500, 68000),  # TP1 hit
            bar("2026-11-07", 72500, 73000, 72000, 72500),  # TP2 hit
        ]
        res = backtest(bars, PLAN, trend_ma_window=3)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        self.assertEqual(res["plan_a_blocked_by_trend"], 0)

    def test_trend_filter_never_blocks_plan_b(self):
        # Dip-buy is counter-trend by design: the MA gate must not stop it,
        # even during warm-up (fewer than N prior closes).
        bars = [
            bar("2026-11-01", 60000, 61000, 59500, 60000),
            bar("2026-11-02", 60000, 60500, 57800, 59000),  # low in dip zone
            bar("2026-11-03", 59000, 63000, 58500, 62500),  # TP1 hit
            bar("2026-11-04", 62500, 65500, 62000, 65000),  # TP2 hit
        ]
        res = backtest(bars, PLAN, trend_ma_window=3)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        self.assertEqual(res["plan_a_blocked_by_trend"], 0)

    def test_invalid_trend_window_rejected(self):
        bars = [bar("2026-11-01", 60000, 61000, 59500, 60000),
                bar("2026-11-02", 60000, 61000, 59500, 60000)]
        for bad in (0, 1, -5, "50", 2.5, True):
            with self.assertRaises(ValueError, msg=f"window={bad!r}"):
                backtest(bars, PLAN, trend_ma_window=bad)

    def test_regime_filter_blocks_plan_b_in_downtrend(self):
        # Falling closes with a dip into the zone: without a regime
        # filter Plan B fires; with MA-3 it never does (prev close is
        # always below its own 3-bar average).
        bars = [
            bar("2026-11-01", 60000, 61000, 59500, 60000),
            bar("2026-11-02", 59500, 60000, 57800, 59000),  # low in zone
            bar("2026-11-03", 59000, 59500, 57800, 58500),  # low in zone
            bar("2026-11-04", 58500, 59000, 57800, 58000),
            bar("2026-11-05", 58000, 58500, 57500, 57800),
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3)
        self.assertEqual(res["trades"], 0)
        self.assertGreater(res["plan_b_blocked_by_regime"], 0)
        res_nofilter = backtest(bars, PLAN)
        self.assertGreater(res_nofilter["trades"], 0)
        self.assertEqual(res_nofilter["plan_b_blocked_by_regime"], 0)
        self.assertIsNone(res_nofilter["plan_b_regime_ma_window"])

    def test_regime_filter_never_blocks_plan_a(self):
        # Rising closes above the breakout: Plan A fires even while the
        # regime gate is warming up (fewer than N prior closes).
        bars = [
            bar("2026-11-01", 60000, 60500, 59500, 60000),
            bar("2026-11-02", 61000, 61500, 60500, 61000),
            bar("2026-11-03", 62000, 62500, 61500, 62000),
            bar("2026-11-04", 63000, 63500, 62500, 63000),  # close > breakout
            bar("2026-11-05", 64000, 64500, 63500, 64000),  # enter @ close
            bar("2026-11-06", 68000, 68500, 67500, 68000),  # TP1 hit
            bar("2026-11-07", 72500, 73000, 72000, 72500),  # TP2 hit
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        self.assertEqual(res["plan_b_blocked_by_regime"], 0)

    def test_invalid_regime_window_rejected(self):
        bars = [bar("2026-11-01", 60000, 61000, 59500, 60000),
                bar("2026-11-02", 60000, 61000, 59500, 60000)]
        for bad in (0, 1, -5, "50", 2.5, True):
            with self.assertRaises(ValueError, msg=f"window={bad!r}"):
                backtest(bars, PLAN, plan_b_regime_ma_window=bad)


if __name__ == "__main__":
    unittest.main()
