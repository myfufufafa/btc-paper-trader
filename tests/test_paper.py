"""Tests for the paper account and position sizing."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.paper import PaperAccount
from btc_paper_trader.risk import qty_for_risk


class TestPaperAccount(unittest.TestCase):
    def test_buy_and_sell_round_trip(self):
        acct = PaperAccount(1000.0)
        acct.buy(0.01, 60000)
        self.assertAlmostEqual(acct.cash, 400.0)
        self.assertAlmostEqual(acct.qty, 0.01)
        pnl = acct.sell(0.01, 61000)
        self.assertAlmostEqual(pnl, 10.0)
        self.assertAlmostEqual(acct.cash, 1010.0)
        self.assertEqual(acct.qty, 0.0)

    def test_partial_sell_keeps_entry(self):
        acct = PaperAccount(1000.0)
        acct.buy(0.01, 60000)
        acct.sell(0.005, 61000)
        self.assertAlmostEqual(acct.qty, 0.005)
        self.assertAlmostEqual(acct.entry, 60000.0)

    def test_sell_when_flat_returns_zero(self):
        acct = PaperAccount(1000.0)
        self.assertEqual(acct.sell(0.001, 60000), 0.0)

    def test_sell_more_than_held_sells_all(self):
        acct = PaperAccount(1000.0)
        acct.buy(0.01, 60000)
        pnl = acct.sell(1.0, 61000)
        self.assertAlmostEqual(pnl, 10.0)
        self.assertEqual(acct.qty, 0.0)

    def test_insufficient_cash_rejected(self):
        acct = PaperAccount(100.0)
        with self.assertRaises(ValueError):
            acct.buy(0.01, 60000)

    def test_negative_qty_rejected(self):
        acct = PaperAccount(1000.0)
        with self.assertRaises(ValueError):
            acct.buy(-0.01, 60000)
        with self.assertRaises(ValueError):
            acct.sell(-0.01, 60000)

    def test_nonpositive_price_rejected(self):
        acct = PaperAccount(1000.0)
        with self.assertRaises(ValueError):
            acct.buy(0.01, 0)
        with self.assertRaises(ValueError):
            acct.sell(0.01, -1)

    def test_equity(self):
        acct = PaperAccount(1000.0)
        acct.buy(0.01, 60000)
        self.assertAlmostEqual(acct.equity(61000), 1010.0)


class TestQtyForRisk(unittest.TestCase):
    def test_basic_sizing(self):
        # $50 risk, $5000 stop distance -> 0.01 BTC (notional $630 < cap)
        self.assertAlmostEqual(qty_for_risk(63000, 58000, 50, 1000), 0.01)

    def test_max_notional_cap(self):
        # uncapped qty would be 0.1 BTC = $6000 notional -> capped to $500,
        # floored to the 0.001 step -> 0.008 BTC = $480 notional
        qty = qty_for_risk(60000, 59500, 50, 500)
        self.assertAlmostEqual(qty, 0.008)
        self.assertAlmostEqual(qty * 60000, 480.0, places=1)

    def test_zero_risk_distance_returns_zero(self):
        self.assertEqual(qty_for_risk(60000, 60000, 50, 500), 0.0)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            qty_for_risk(0, 58000, 50, 500)
        with self.assertRaises(ValueError):
            qty_for_risk(60000, 58000, 0, 500)
        with self.assertRaises(ValueError):
            qty_for_risk(60000, 58000, 50, 0)


if __name__ == "__main__":
    unittest.main()
