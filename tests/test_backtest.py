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

    def test_regime_slope_blocks_plan_b_when_ma_falling(self):
        # Falling closes: MA-3 now (58500) < MA-3 two bars ago (59000),
        # so slope mode blocks the dip-buy that binary... would also
        # block here — the point is the slope rule itself fires.
        bars = [
            bar("2026-11-01", 60000, 61000, 59500, 60000),
            bar("2026-11-02", 59500, 60000, 57800, 59000),  # low in zone
            bar("2026-11-03", 59000, 59500, 57800, 58500),  # low in zone
            bar("2026-11-04", 58500, 59000, 57800, 58000),
            bar("2026-11-05", 58000, 58500, 57500, 57800),
            bar("2026-11-06", 57800, 58000, 57500, 57600),
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3,
                       plan_b_regime_mode="slope", plan_b_regime_slope_bars=2)
        self.assertEqual(res["trades"], 0)
        self.assertGreater(res["plan_b_blocked_by_regime"], 0)
        self.assertEqual(res["plan_b_regime_mode"], "slope")

    def test_regime_slope_allows_plan_b_when_ma_rising(self):
        # Rising closes, all above the Plan B cancel level: MA-3 now
        # (58100) > MA-3 two bars ago (57900), so slope mode lets the
        # dip-buy through; TP1 then TP2 complete the round trip.
        bars = [
            bar("2026-11-01", 58100, 58400, 58100, 58100),
            bar("2026-11-02", 58200, 58500, 58200, 58200),
            bar("2026-11-03", 58300, 58600, 58300, 58300),
            bar("2026-11-04", 58400, 58700, 58400, 58400),
            bar("2026-11-05", 58500, 58800, 58500, 58500),
            # Dip into the zone intraday; prev close 58500 > zone top.
            bar("2026-11-06", 58500, 58800, 57900, 58400),
            bar("2026-11-07", 58400, 63000, 58300, 62500),  # TP1 hit
            bar("2026-11-08", 62500, 65500, 62000, 65000),  # TP2 hit
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3,
                       plan_b_regime_mode="slope", plan_b_regime_slope_bars=2)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["wins"], 1)
        self.assertEqual(res["plan_b_blocked_by_regime"], 0)

    def test_regime_distance_blocks_only_deep_downtrend(self):
        # Ten closes just under the breakout, then a sharp drop: at the
        # dip bar the prev close (60000) sits 3.2% below MA-10 (61975),
        # deeper than the 3% threshold, so the dip-buy is blocked.
        # (A short MA adapts too fast to hold the gap, so this test uses
        # a 10-bar window; all closes stay below the breakout so Plan A
        # never fires, and above the Plan B cancel level.)
        bars = [
            bar("2026-11-01", 62400, 62700, 62100, 62400),
            bar("2026-11-02", 62350, 62650, 62050, 62350),
            bar("2026-11-03", 62300, 62600, 62000, 62300),
            bar("2026-11-04", 62250, 62550, 61950, 62250),
            bar("2026-11-05", 62200, 62500, 61900, 62200),
            bar("2026-11-06", 62150, 62450, 61850, 62150),
            bar("2026-11-07", 62100, 62400, 61800, 62100),
            bar("2026-11-08", 62050, 62350, 61750, 62050),
            bar("2026-11-09", 62000, 62300, 61700, 62000),
            bar("2026-11-10", 61950, 62250, 61650, 61950),
            bar("2026-11-11", 61950, 62250, 59500, 60000),  # sharp drop
            bar("2026-11-12", 60000, 60500, 57900, 59500),  # low in zone
            bar("2026-11-13", 59500, 60000, 59000, 59800),
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=10,
                       plan_b_regime_mode="distance",
                       plan_b_regime_distance_pct=3.0)
        self.assertEqual(res["trades"], 0)
        self.assertGreater(res["plan_b_blocked_by_regime"], 0)
        self.assertEqual(res["plan_b_regime_mode"], "distance")

    def test_regime_distance_allows_shallow_dip(self):
        # Gentle drift: prev close 61000 is only 0.8% below MA-3 (61500),
        # inside the 3% band, so the dip-buy is taken.
        bars = [
            bar("2026-11-01", 62000, 62500, 61500, 62000),
            bar("2026-11-02", 61500, 62000, 61000, 61500),
            bar("2026-11-03", 61000, 61500, 60500, 61000),
            bar("2026-11-04", 61000, 61500, 57900, 60500),  # low in zone
            bar("2026-11-05", 60500, 63000, 60000, 62500),
            bar("2026-11-06", 62500, 65500, 62000, 65000),
        ]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3,
                       plan_b_regime_mode="distance",
                       plan_b_regime_distance_pct=3.0)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["plan_b_blocked_by_regime"], 0)

    def test_invalid_regime_mode_params_rejected(self):
        bars = [bar("2026-11-01", 60000, 61000, 59500, 60000),
                bar("2026-11-02", 60000, 61000, 59500, 60000)]
        for bad in ("BINARY", "ma", "", None, 3):
            with self.assertRaises(ValueError, msg=f"mode={bad!r}"):
                backtest(bars, PLAN, plan_b_regime_ma_window=3,
                         plan_b_regime_mode=bad)
        for bad in (0, -1, "10", 2.5, True):
            with self.assertRaises(ValueError, msg=f"slope_bars={bad!r}"):
                backtest(bars, PLAN, plan_b_regime_ma_window=3,
                         plan_b_regime_mode="slope",
                         plan_b_regime_slope_bars=bad)
        for bad in (0, 100, -1, "3", True):
            with self.assertRaises(ValueError, msg=f"distance_pct={bad!r}"):
                backtest(bars, PLAN, plan_b_regime_ma_window=3,
                         plan_b_regime_mode="distance",
                         plan_b_regime_distance_pct=bad)

    def test_regime_mode_defaults_to_binary(self):
        bars = [bar("2026-11-01", 60000, 61000, 59500, 60000),
                bar("2026-11-02", 60000, 61000, 59500, 60000)]
        res = backtest(bars, PLAN, plan_b_regime_ma_window=3)
        self.assertEqual(res["plan_b_regime_mode"], "binary")
        res_nofilter = backtest(bars, PLAN)
        self.assertIsNone(res_nofilter["plan_b_regime_mode"])


if __name__ == "__main__":
    unittest.main()
