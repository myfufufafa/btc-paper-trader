"""Offline tests for the multiple-testing ("luck") checks.

Reference values are the textbook ones (also the worked examples in
51bodila/quant-trading-math, MIT — formulas re-derived, no code
copied): 20 trials at 5% -> 64% false-win chance; expected max
Sharpe of 50 trials with sr_std 0.5 -> 1.14; PSR(0.1, 0, 100) -> 0.84.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.luck import (
    bonferroni_alpha,
    deflated_sharpe_ratio,
    equity_returns,
    expected_false_wins,
    expected_max_sharpe,
    grid_luck_summary,
    prob_at_least_one_false_win,
    probabilistic_sharpe_ratio,
    sharpe_ratio,
    tests_for_false_win_prob,
)


class TestFalseWin(unittest.TestCase):
    def test_twenty_trials_sixty_four_percent(self):
        self.assertAlmostEqual(
            prob_at_least_one_false_win(20, 0.05), 0.6415, places=3)

    def test_grid_of_81_is_near_certain(self):
        # The refit_levels.py grid: best-of-81 at 5% is luck by default.
        self.assertAlmostEqual(
            prob_at_least_one_false_win(81, 0.05), 0.9843, places=3)

    def test_one_trial_is_alpha(self):
        self.assertAlmostEqual(
            prob_at_least_one_false_win(1, 0.05), 0.05)

    def test_expected_false_wins(self):
        self.assertEqual(expected_false_wins(20, 0.05), 1.0)
        self.assertAlmostEqual(expected_false_wins(81, 0.05), 4.05)

    def test_bonferroni(self):
        self.assertEqual(bonferroni_alpha(0.05, 20), 0.0025)
        self.assertAlmostEqual(bonferroni_alpha(0.05, 81),
                               0.000617, places=6)

    def test_tests_for_target_prob(self):
        self.assertAlmostEqual(tests_for_false_win_prob(0.5, 0.05),
                               13.5, places=1)
        # Round-trip: that many trials really reach the target.
        n = tests_for_false_win_prob(0.9, 0.05)
        self.assertAlmostEqual(1 - 0.95 ** n, 0.9, places=9)

    def test_validation(self):
        for bad in (0, -3, 2.5, True, "81"):
            with self.assertRaises(ValueError):
                prob_at_least_one_false_win(bad)
        for bad_alpha in (0.0, 1.0, -0.05, float("nan")):
            with self.assertRaises(ValueError):
                prob_at_least_one_false_win(10, bad_alpha)
        with self.assertRaises(ValueError):
            tests_for_false_win_prob(1.0)


class TestExpectedMaxSharpe(unittest.TestCase):
    def test_reference_value(self):
        self.assertAlmostEqual(expected_max_sharpe(50, 0.5), 1.14,
                               places=2)

    def test_one_trial_no_selection(self):
        self.assertEqual(expected_max_sharpe(1, 0.5), 0.0)

    def test_zero_spread_no_hurdle(self):
        self.assertEqual(expected_max_sharpe(81, 0.0), 0.0)

    def test_hurdle_grows_with_trials(self):
        hurdles = [expected_max_sharpe(n, 0.1)
                   for n in (2, 10, 50, 81, 500)]
        self.assertEqual(hurdles, sorted(hurdles))
        self.assertGreater(hurdles[-1], hurdles[0])

    def test_scales_with_sr_std(self):
        self.assertAlmostEqual(expected_max_sharpe(50, 1.0),
                               2 * expected_max_sharpe(50, 0.5))

    def test_validation(self):
        with self.assertRaises(ValueError):
            expected_max_sharpe(50, -0.1)
        with self.assertRaises(ValueError):
            expected_max_sharpe(0, 0.5)


class TestProbabilisticAndDeflated(unittest.TestCase):
    def test_psr_reference_value(self):
        self.assertAlmostEqual(
            probabilistic_sharpe_ratio(0.1, 0.0, 100), 0.84, places=2)

    def test_psr_at_benchmark_is_half(self):
        self.assertAlmostEqual(
            probabilistic_sharpe_ratio(0.1, 0.1, 100), 0.5)

    def test_more_obs_more_confidence(self):
        short = probabilistic_sharpe_ratio(0.1, 0.0, 25)
        long = probabilistic_sharpe_ratio(0.1, 0.0, 400)
        self.assertLess(short, long)

    def test_negative_skew_hurts(self):
        plain = probabilistic_sharpe_ratio(0.1, 0.0, 100)
        skewed = probabilistic_sharpe_ratio(0.1, 0.0, 100, skew=-1.0)
        self.assertLess(skewed, plain)

    def test_dsr_single_trial_equals_psr(self):
        self.assertAlmostEqual(
            deflated_sharpe_ratio(0.1, 1, 0.05, 100),
            probabilistic_sharpe_ratio(0.1, 0.0, 100))

    def test_dsr_falls_as_trials_grow(self):
        # Same Sharpe, more selection behind it -> less believable.
        values = [deflated_sharpe_ratio(0.15, n, 0.05, 90)
                  for n in (1, 10, 81, 500)]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_validation(self):
        with self.assertRaises(ValueError):
            probabilistic_sharpe_ratio(0.1, 0.0, 1)
        with self.assertRaises(ValueError):
            # kurtosis so low the variance term goes non-positive
            probabilistic_sharpe_ratio(2.0, 0.0, 100, kurtosis=0.0)
        with self.assertRaises(ValueError):
            deflated_sharpe_ratio(float("inf"), 10, 0.05, 90)


class TestSharpeAndReturns(unittest.TestCase):
    def test_sharpe_known_series(self):
        # mean 0.01; deviations +-0.01 -> sample sd = 0.01*sqrt(4/3),
        # so per-period Sharpe = sqrt(3)/2.
        self.assertAlmostEqual(
            sharpe_ratio([0.02, 0.0, 0.02, 0.0]), math.sqrt(3) / 2)

    def test_sharpe_sign_and_scale(self):
        up = sharpe_ratio([0.03, 0.01, 0.02, 0.0])
        down = sharpe_ratio([-0.03, -0.01, -0.02, 0.0])
        self.assertGreater(up, 0)
        self.assertAlmostEqual(up, -down)

    def test_flat_series_is_zero(self):
        self.assertEqual(sharpe_ratio([0.0] * 90), 0.0)

    def test_constant_nonzero_rejected(self):
        with self.assertRaises(ValueError):
            sharpe_ratio([0.01, 0.01, 0.01])

    def test_too_few_returns(self):
        with self.assertRaises(ValueError):
            sharpe_ratio([0.01])

    def test_equity_returns(self):
        rets = equity_returns([1000.0, 1100.0, 990.0])
        self.assertAlmostEqual(rets[0], 0.1)
        self.assertAlmostEqual(rets[1], -0.1)

    def test_equity_returns_validation(self):
        with self.assertRaises(ValueError):
            equity_returns([1000.0])
        with self.assertRaises(ValueError):
            equity_returns([1000.0, 0.0, 500.0][::-1])


class TestGridSummary(unittest.TestCase):
    def test_summary_shape_and_values(self):
        sharpes = [0.0] * 80 + [0.2]
        summary = grid_luck_summary(sharpes, 0.2, n_obs=90)
        self.assertEqual(summary["trials"], 81)
        self.assertAlmostEqual(
            summary["prob_at_least_one_false_win"], 0.9843, places=3)
        self.assertAlmostEqual(summary["expected_false_wins"], 4.05)
        self.assertGreater(summary["expected_max_sharpe"], 0)
        self.assertIn("deflated_sharpe_ratio", summary)
        self.assertIsInstance(summary["beats_luck_hurdle"], bool)

    def test_weak_best_does_not_beat_hurdle(self):
        # Best Sharpe barely above a wide-spread grid = luck territory.
        sharpes = [-0.1, 0.0, 0.05, 0.1] * 20 + [0.11]
        summary = grid_luck_summary(sharpes, 0.11, n_obs=90)
        self.assertFalse(summary["beats_luck_hurdle"])

    def test_strong_best_beats_hurdle(self):
        sharpes = [0.0] * 80 + [0.5]
        summary = grid_luck_summary(sharpes, 0.5, n_obs=250)
        self.assertTrue(summary["beats_luck_hurdle"])

    def test_empty_grid_rejected(self):
        with self.assertRaises(ValueError):
            grid_luck_summary([], 0.1, n_obs=90)


if __name__ == "__main__":
    unittest.main()
