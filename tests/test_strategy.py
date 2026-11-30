"""Tests for the two-plan strategy state machine."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.strategy import PlanStrategy

PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}


class TestPlanA(unittest.TestCase):
    def test_wait_without_setup(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(st.evaluate(59884, 60000)["action"], "WAIT")

    def test_full_plan_a_cycle(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(st.evaluate(63000, 63000)["action"], "ENTER_A")
        self.assertEqual(st.evaluate(64000, 63000)["action"], "HOLD")
        self.assertEqual(st.evaluate(68000, 63000)["action"], "TP1")
        # After TP1 the stop moves to breakeven (entry 63000).
        self.assertEqual(st.evaluate(65000, 63000)["action"], "HOLD")
        self.assertEqual(st.evaluate(72500, 63000)["action"], "TP2")

    def test_no_reentry_on_same_daily_close(self):
        st = PlanStrategy(PLAN)
        st.evaluate(63000, 63000)  # ENTER_A
        st.evaluate(68000, 63000)  # TP1
        st.evaluate(72500, 63000)  # TP2, back to FLAT
        self.assertEqual(st.evaluate(72500, 63000)["action"], "WAIT")

    def test_reentry_on_new_daily_close(self):
        st = PlanStrategy(PLAN)
        st.evaluate(63000, 63000)  # ENTER_A
        st.evaluate(68000, 63000)  # TP1
        st.evaluate(72500, 63000)  # TP2
        self.assertEqual(st.evaluate(64000, 64000)["action"], "ENTER_A")

    def test_trend_gate_blocks_plan_a_only(self):
        st = PlanStrategy(PLAN)
        # Same setup, trend filter off: breakout is blocked...
        self.assertEqual(st.evaluate(63000, 63000, trend_ok=False)["action"],
                         "WAIT")
        # ...but the dip-buy still fires.
        self.assertEqual(st.evaluate(58000, 60000, trend_ok=False)["action"],
                         "ENTER_B")
        # And with the filter on, Plan A fires as before.
        st2 = PlanStrategy(PLAN)
        self.assertEqual(st2.evaluate(63000, 63000, trend_ok=True)["action"],
                         "ENTER_A")

    def test_sl_hit(self):
        st = PlanStrategy(PLAN)
        st.evaluate(63000, 63000)
        out = st.evaluate(58000, 63000)
        self.assertEqual(out["action"], "SL_HIT")
        self.assertEqual(st.state, "FLAT")

    def test_sl_after_tp1_is_breakeven(self):
        st = PlanStrategy(PLAN)
        st.evaluate(63000, 63000)
        st.evaluate(68000, 63000)  # TP1 -> SL moves to entry 63000
        out = st.evaluate(63000, 63000)
        self.assertEqual(out["action"], "SL_HIT")


class TestPlanB(unittest.TestCase):
    def test_enter_b_in_dip_zone(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(st.evaluate(57800, 60000)["action"], "ENTER_B")

    def test_plan_b_sl(self):
        st = PlanStrategy(PLAN)
        st.evaluate(57800, 60000)
        self.assertEqual(st.evaluate(55500, 60000)["action"], "SL_HIT")

    def test_plan_b_cancelled_by_low_close(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(
            st.evaluate(60000, 57000)["action"], "PLAN_B_CANCELLED")
        self.assertEqual(st.evaluate(57800, 57000)["action"], "WAIT")

    def test_plan_b_not_cancelled_above_threshold(self):
        st = PlanStrategy(PLAN)
        st.evaluate(60000, 58000)
        self.assertEqual(st.evaluate(57800, 58000)["action"], "ENTER_B")


class TestRegimeGate(unittest.TestCase):
    def test_regime_gate_blocks_plan_b_only(self):
        st = PlanStrategy(PLAN)
        # Dip-buy blocked while the regime filter says down...
        self.assertEqual(
            st.evaluate(57800, 60000, regime_ok=False)["action"], "WAIT")
        # ...but the breakout still fires.
        self.assertEqual(
            st.evaluate(63000, 63000, regime_ok=False)["action"], "ENTER_A")

    def test_regime_gate_default_allows_plan_b(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(st.evaluate(57800, 60000)["action"], "ENTER_B")

    def test_both_gates_block_both_plans(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(
            st.evaluate(63000, 63000, trend_ok=False,
                        regime_ok=False)["action"], "WAIT")
        self.assertEqual(
            st.evaluate(57800, 60000, trend_ok=False,
                        regime_ok=False)["action"], "WAIT")


class TestValidation(unittest.TestCase):
    def test_bad_price_rejected(self):
        st = PlanStrategy(PLAN)
        for bad in (0, -1, float("nan"), float("inf"), "60000"):
            with self.assertRaises(ValueError, msg=f"price={bad!r}"):
                st.evaluate(bad, 60000)

    def test_bad_daily_close_rejected(self):
        st = PlanStrategy(PLAN)
        with self.assertRaises(ValueError):
            st.evaluate(60000, -5)

    def test_none_daily_close_ok(self):
        st = PlanStrategy(PLAN)
        self.assertEqual(st.evaluate(57800, None)["action"], "ENTER_B")

    def test_inconsistent_plan_rejected(self):
        bad = dict(PLAN, plan_a_tp1=60000)  # tp1 below breakout
        with self.assertRaises(ValueError):
            PlanStrategy(bad)

    def test_missing_key_rejected(self):
        bad = {k: v for k, v in PLAN.items() if k != "plan_a_sl"}
        with self.assertRaises(ValueError):
            PlanStrategy(bad)


if __name__ == "__main__":
    unittest.main()
