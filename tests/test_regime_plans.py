"""Tests for regime-dependent plans (v0.5.0) and the plan allowlist.

The allowlist tests cover the mass-assignment defence: a plan JSON with
an unknown key must fail loudly instead of being silently ignored.
The regime tests cover plan switching by trend regime, the warm-up
default, and the rule that an open position keeps its entry plan.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.backtest import backtest
from btc_paper_trader.strategy import PlanStrategy, validate_plan

PLAN_UP = {
    "plan_a_breakout": 60500.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}

PLAN_DOWN = {
    "plan_a_breakout": 70000.0, "plan_a_sl": 65000.0,
    "plan_a_tp1": 72000.0, "plan_a_tp2": 75000.0,
    "plan_b_zone_low": 67000.0, "plan_b_zone_high": 67500.0,
    "plan_b_sl": 64000.0, "plan_b_tp1": 69000.0, "plan_b_tp2": 71000.0,
    "plan_b_cancel_close_below": 67050.0,
}


def bar(date, open_, high, low, close):
    return {"date": date, "open": open_, "high": high,
            "low": low, "close": close}


class TestPlanAllowlist(unittest.TestCase):
    def test_unknown_key_rejected(self):
        bad = dict(PLAN_UP, role="admin")
        with self.assertRaises(ValueError):
            validate_plan(bad)

    def test_non_dict_rejected(self):
        with self.assertRaises(ValueError):
            validate_plan(["plan_a_breakout", 62550.0])
        with self.assertRaises(ValueError):
            validate_plan(None)

    def test_missing_key_still_rejected(self):
        bad = {k: v for k, v in PLAN_UP.items() if k != "plan_a_sl"}
        with self.assertRaises(ValueError):
            validate_plan(bad)

    def test_load_plan_rejects_non_object_json(self):
        from cli import load_plan
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                        delete=False) as f:
            json.dump([1, 2, 3], f)
            path = f.name
        try:
            with self.assertRaises(ValueError):
                load_plan(path)
        finally:
            os.unlink(path)


class TestUsePlan(unittest.TestCase):
    def test_swap_while_flat(self):
        st = PlanStrategy(PLAN_UP)
        st.use_plan(PLAN_DOWN)
        self.assertEqual(st.plan["plan_a_breakout"], 70000.0)
        # The swapped-in plan is live: its breakout triggers Plan A.
        self.assertEqual(st.evaluate(71000, 71000)["action"], "ENTER_A")

    def test_swap_while_open_refused(self):
        st = PlanStrategy(PLAN_UP)
        st.evaluate(63000, 63000)  # ENTER_A with the up plan
        with self.assertRaises(ValueError):
            st.use_plan(PLAN_DOWN)
        # The open position still uses the entry plan's stop.
        self.assertEqual(st.evaluate(59000, 63000)["action"], "HOLD")

    def test_swap_validates_new_plan(self):
        st = PlanStrategy(PLAN_UP)
        with self.assertRaises(ValueError):
            st.use_plan(dict(PLAN_DOWN, plan_a_sl=99999.0))


class TestRegimePlans(unittest.TestCase):
    def test_up_regime_uses_up_plan_breakout(self):
        # Rising closes: prev close above MA-2, so regime is "up".
        # The up plan's breakout (60500) triggers; the down plan's
        # breakout (70000) would not.
        bars = [
            bar("2026-01-01", 60000, 60000, 60000, 60000),
            bar("2026-01-02", 61000, 61000, 61000, 61000),
            bar("2026-01-03", 62000, 62000, 62000, 62000),
            bar("2026-01-04", 62000, 62000, 62000, 62000),
        ]
        r = backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN},
                     regime_ma_window=2)
        self.assertEqual(r["trades"], 1)
        self.assertEqual(r["trade_log"][0][0], "BUY")
        self.assertEqual(r["trade_log"][0][2], 62000)
        self.assertEqual(r["round_trip_spans"][0]["entry_date"], "2026-01-03")

    def test_down_regime_uses_down_plan_zone(self):
        # Falling closes: prev close below MA-2, so regime is "down".
        # The down plan's dip zone (67000-67500) triggers; the up
        # plan's zone (57700-58000) would not.
        bars = [
            bar("2026-01-01", 70000, 70000, 70000, 70000),
            bar("2026-01-02", 69000, 69000, 69000, 69000),
            bar("2026-01-03", 68000, 68000, 67200, 67400),
            bar("2026-01-04", 67400, 67400, 67400, 67400),
        ]
        r = backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN},
                     regime_ma_window=2, trend_ma_window=2)
        self.assertEqual(r["trades"], 1)
        self.assertEqual(r["trade_log"][0][0], "BUY")
        self.assertEqual(r["trade_log"][0][2], 67400)
        self.assertEqual(r["round_trip_spans"][0]["entry_date"], "2026-01-03")

    def test_warmup_defaults_to_up_plan(self):
        # Only two bars: the MA-10 regime does not exist yet, so the
        # warm-up default ("up") applies and the up plan's zone fires.
        bars = [
            bar("2026-01-01", 60000, 60000, 60000, 60000),
            bar("2026-01-02", 60000, 60000, 57900, 57900),
            bar("2026-01-03", 57900, 57900, 57900, 57900),
        ]
        r = backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN},
                     regime_ma_window=10)
        self.assertEqual(r["trades"], 1)
        self.assertEqual(r["trade_log"][0][2], 57900)

    def test_open_position_keeps_entry_plan_after_regime_flip(self):
        # Enter Plan A with the up plan (SL 58000), then the regime
        # flips down (down plan SL 65000). Price 60000 would stop out
        # the down plan but not the up plan: the position must survive
        # until the forced close at the last bar.
        bars = [
            bar("2026-01-01", 60000, 60000, 60000, 60000),
            bar("2026-01-02", 61000, 61000, 61000, 61000),
            bar("2026-01-03", 62000, 62000, 62000, 62000),  # ENTER_A @62000
            bar("2026-01-04", 62000, 62000, 61500, 61500),  # still up
            bar("2026-01-05", 61500, 61500, 60000, 60000),  # flips down
            bar("2026-01-06", 60000, 60000, 60000, 60000),  # forced close
        ]
        r = backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN},
                     regime_ma_window=2)
        self.assertEqual(r["trades"], 1)
        self.assertEqual(len(r["trade_log"]), 2)
        self.assertEqual(r["trade_log"][0][0], "BUY")
        self.assertEqual(r["trade_log"][0][2], 62000)  # entry at bar 3 close
        self.assertEqual(r["trade_log"][1][2], 60000)  # exit at last close
        self.assertEqual(r["round_trip_spans"][0]["entry_date"], "2026-01-03")
        self.assertEqual(r["round_trip_spans"][0]["exit_date"], "2026-01-06")

    def test_single_plan_run_reports_spans(self):
        bars = [
            bar("2026-01-01", 60000, 60000, 60000, 60000),
            bar("2026-01-02", 63000, 63000, 63000, 63000),
            bar("2026-01-03", 63000, 68000, 63000, 68000),
            bar("2026-01-04", 68000, 72500, 68000, 72500),
        ]
        r = backtest(bars, PLAN_UP)
        # Plan A fires on bar 3 (prev close 63000 above the 60500 breakout).
        self.assertEqual(r["round_trip_spans"][0]["entry_date"], "2026-01-03")
        self.assertEqual(r["round_trip_spans"][0]["exit_date"], "2026-01-04")
        self.assertFalse(r["plan_by_regime"])
        self.assertIsNone(r["regime_ma_window"])

    def test_validation_errors(self):
        bars = [
            bar("2026-01-01", 60000, 60000, 60000, 60000),
            bar("2026-01-02", 61000, 61000, 61000, 61000),
        ]
        with self.assertRaises(ValueError):
            backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP}, regime_ma_window=2)
        with self.assertRaises(ValueError):
            backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN})
        with self.assertRaises(ValueError):
            backtest(bars, PLAN_UP, regime_ma_window=2)
        with self.assertRaises(ValueError):
            backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP, "down": PLAN_DOWN},
                     regime_ma_window=1)
        with self.assertRaises(ValueError):
            backtest(bars, PLAN_UP,
                     plan_by_regime={"up": PLAN_UP,
                                     "down": dict(PLAN_DOWN, extra=1)},
                     regime_ma_window=2)


class TestCliPlanFlag(unittest.TestCase):
    """Regression: --plan must stay unambiguous now that --plan-up and
    --plan-down exist on the same subparser (argparse prefix matching
    broke `backtest --plan X` on 2026-12-03), in both positions."""

    def _run_cli(self, argv):
        import subprocess
        root = os.path.join(os.path.dirname(__file__), "..")
        return subprocess.run([sys.executable, "cli.py"] + argv,
                              cwd=root, capture_output=True, text=True)

    def test_backtest_plan_after_subcommand(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                        delete=False) as f:
            json.dump(PLAN_UP, f)
            path = f.name
        try:
            r = self._run_cli(["backtest", "--csv", "data/btc_daily.csv",
                               "--plan", path])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("total return", r.stdout)
        finally:
            os.unlink(path)

    def test_backtest_plan_before_subcommand(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                        delete=False) as f:
            json.dump(PLAN_UP, f)
            path = f.name
        try:
            r = self._run_cli(["--plan", path, "backtest",
                               "--csv", "data/btc_daily.csv"])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("total return", r.stdout)
        finally:
            os.unlink(path)

    def test_backtest_plan_unknown_key_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                        delete=False) as f:
            json.dump(dict(PLAN_UP, role="admin"), f)
            path = f.name
        try:
            r = self._run_cli(["backtest", "--csv", "data/btc_daily.csv",
                               "--plan", path])
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unknown keys", r.stderr)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
