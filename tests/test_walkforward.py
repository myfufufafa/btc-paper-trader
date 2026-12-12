"""Tests for walk-forward evaluation + pre-flight checklist (offline)."""
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.walkforward import preflight, split_folds, walk_forward

PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}

START = date(2026, 1, 1)


def flat_bars(n, price=60000.0, start=START):
    """n consecutive flat bars (no entries: close never breaks out,
    low never reaches the dip zone)."""
    return [{"date": (start + timedelta(days=i)).isoformat(),
             "open": price, "high": price + 500,
             "low": price - 500, "close": price}
            for i in range(n)]


def status_of(findings, check):
    return next(f["status"] for f in findings if f["check"] == check)


class TestSplitFolds(unittest.TestCase):
    def test_default_step_tiles_test_windows_without_overlap(self):
        folds = split_folds(flat_bars(180), train_bars=90, test_bars=30)
        self.assertEqual(len(folds), 3)
        test_starts = [test[0]["date"] for _, test in folds]
        self.assertEqual(test_starts, ["2026-04-01", "2026-05-01",
                                       "2026-05-31"])
        seen = [b["date"] for _, test in folds for b in test]
        self.assertEqual(len(seen), len(set(seen)))  # no bar twice

    def test_trailing_partial_fold_is_dropped(self):
        # 100 bars, 90+30 needed per fold: zero full folds, not padded.
        self.assertEqual(split_folds(flat_bars(100), 90, 30), [])
        # 119 bars: still short of one fold.
        self.assertEqual(split_folds(flat_bars(119), 90, 30), [])
        self.assertEqual(len(split_folds(flat_bars(120), 90, 30)), 1)

    def test_custom_step(self):
        folds = split_folds(flat_bars(150), 90, 30, step=15)
        self.assertEqual(len(folds), 3)  # starts 0, 15, 30

    def test_invalid_windows_rejected(self):
        bars = flat_bars(200)
        for kwargs in ({"train_bars": 1, "test_bars": 30},
                       {"train_bars": 90, "test_bars": 1},
                       {"train_bars": 90, "test_bars": 30, "step": 0},
                       {"train_bars": True, "test_bars": 30},
                       {"train_bars": 90.0, "test_bars": 30}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                split_folds(bars, **kwargs)


class TestWalkForward(unittest.TestCase):
    def test_flat_market_every_fold_zero(self):
        result = walk_forward(flat_bars(180), PLAN,
                              train_bars=90, test_bars=30)
        summary = result["summary"]
        self.assertEqual(summary["folds"], 3)
        self.assertEqual(summary["positive_oos_folds"], 0)
        self.assertEqual(summary["median_oos_return_pct"], 0.0)
        self.assertEqual(summary["worst_oos_return_pct"], 0.0)
        self.assertEqual(summary["degradation_pct_points"], 0.0)
        self.assertEqual(summary["total_oos_trades"], 0)
        for fold in result["folds"]:
            self.assertEqual(fold["in_sample"]["trades"], 0)
            self.assertEqual(fold["out_of_sample"]["trades"], 0)

    def test_fold_periods_are_chronological_and_adjacent(self):
        result = walk_forward(flat_bars(180), PLAN,
                              train_bars=90, test_bars=30)
        first = result["folds"][0]
        self.assertEqual(first["train_period"],
                         ["2026-01-01", "2026-03-31"])
        self.assertEqual(first["test_period"],
                         ["2026-04-01", "2026-04-30"])

    def test_not_enough_bars_raises(self):
        with self.assertRaises(ValueError):
            walk_forward(flat_bars(100), PLAN, train_bars=90, test_bars=30)

    def test_kwargs_forwarded_to_backtest(self):
        # A winning Plan A sequence inside the test window; fees must
        # reduce the out-of-sample return versus the no-fee run.
        bars = flat_bars(120)
        bars[90] = {"date": bars[90]["date"], "open": 60000,
                    "high": 63500, "low": 59500, "close": 63000}
        bars[91] = {"date": bars[91]["date"], "open": 63000,
                    "high": 64000, "low": 62500, "close": 63500}
        bars[92] = {"date": bars[92]["date"], "open": 63500,
                    "high": 68500, "low": 63000, "close": 68000}
        bars[93] = {"date": bars[93]["date"], "open": 68000,
                    "high": 73000, "low": 67500, "close": 72500}
        free = walk_forward(bars, PLAN, train_bars=90, test_bars=30)
        paid = walk_forward(bars, PLAN, train_bars=90, test_bars=30,
                            fee_bps=50)
        # 2 trades: the TP2 close (72500) is still above the breakout,
        # so Plan A re-enters on the next flat bar and is closed at
        # the final close for ~zero PnL.
        self.assertEqual(free["summary"]["total_oos_trades"], 2)
        self.assertGreater(
            free["folds"][0]["out_of_sample"]["total_return_pct"], 0)
        self.assertLess(
            paid["folds"][0]["out_of_sample"]["total_return_pct"],
            free["folds"][0]["out_of_sample"]["total_return_pct"])


class TestPreflight(unittest.TestCase):
    def test_clean_inputs_pass_except_fee_warning(self):
        findings = preflight(flat_bars(180), PLAN)
        self.assertEqual(status_of(findings, "plan"), "pass")
        self.assertEqual(status_of(findings, "bar_count"), "pass")
        self.assertEqual(status_of(findings, "dates"), "pass")
        self.assertEqual(status_of(findings, "date_gaps"), "pass")
        self.assertEqual(status_of(findings, "ohlc"), "pass")
        self.assertEqual(status_of(findings, "fees"), "warn")

    def test_fees_modelled_passes(self):
        findings = preflight(flat_bars(180), PLAN, fee_bps=5)
        self.assertEqual(status_of(findings, "fees"), "pass")

    def test_negative_fees_fail(self):
        findings = preflight(flat_bars(180), PLAN, fee_bps=-1)
        self.assertEqual(status_of(findings, "fees"), "fail")

    def test_invalid_plan_fails_but_other_checks_still_run(self):
        findings = preflight(flat_bars(180), {"bogus": 1})
        self.assertEqual(status_of(findings, "plan"), "fail")
        self.assertEqual(status_of(findings, "dates"), "pass")

    def test_too_few_bars(self):
        self.assertEqual(status_of(preflight(flat_bars(1), PLAN),
                                   "bar_count"), "fail")
        self.assertEqual(status_of(preflight(flat_bars(10), PLAN),
                                   "bar_count"), "warn")

    def test_duplicate_and_out_of_order_dates_fail(self):
        bars = flat_bars(60)
        bars[10] = dict(bars[10], date=bars[9]["date"])
        self.assertEqual(status_of(preflight(bars, PLAN), "dates"),
                         "fail")
        bars = flat_bars(60)
        bars[10], bars[11] = bars[11], bars[10]
        self.assertEqual(status_of(preflight(bars, PLAN), "dates"),
                         "fail")

    def test_unparseable_date_fails(self):
        bars = flat_bars(60)
        bars[5] = dict(bars[5], date="not-a-date")
        self.assertEqual(status_of(preflight(bars, PLAN), "dates"),
                         "fail")

    def test_large_gap_warns(self):
        bars = flat_bars(30) + flat_bars(
            30, start=START + timedelta(days=60))
        self.assertEqual(status_of(preflight(bars, PLAN), "date_gaps"),
                         "warn")

    def test_inconsistent_ohlc_fails(self):
        bars = flat_bars(60)
        bars[3] = dict(bars[3], low=bars[3]["high"] + 1)
        self.assertEqual(status_of(preflight(bars, PLAN), "ohlc"),
                         "fail")
        bars = flat_bars(60)
        del bars[3]["close"]
        self.assertEqual(status_of(preflight(bars, PLAN), "ohlc"),
                         "fail")


if __name__ == "__main__":
    unittest.main()
