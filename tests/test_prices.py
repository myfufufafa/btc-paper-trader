"""Tests for the price-feed validation helpers (no network calls)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader import prices


class TestPriceValidation(unittest.TestCase):
    def test_fetch_price_checked_rejects_stale(self):
        with mock.patch.object(prices, "fetch_last_price",
                               return_value=(60000.0, 0.0)):
            with self.assertRaises(ValueError):
                prices.fetch_price_checked(max_age_s=60)

    def test_fetch_price_checked_accepts_fresh(self):
        import time
        with mock.patch.object(prices, "fetch_last_price",
                               return_value=(60000.0, time.time())):
            self.assertEqual(prices.fetch_price_checked(), 60000.0)

    def test_fetch_daily_ohlc_rejects_api_error(self):
        with mock.patch.object(prices, "_get_json",
                               return_value={"error": ["EGeneral:bad"]}):
            with self.assertRaises(ValueError):
                prices.fetch_daily_ohlc()

    def test_fetch_daily_ohlc_rejects_bad_row(self):
        bad = {"error": [], "result": {"XBTUSD": [
            [1700000000, "60000", "59000", "59500", "60000", "1", 1]]}}
        with mock.patch.object(prices, "_get_json", return_value=bad):
            with self.assertRaises(ValueError):
                prices.fetch_daily_ohlc()

    def test_fetch_last_price_rejects_nonpositive(self):
        with mock.patch.object(prices, "_get_json", return_value={
                "error": [], "result": {"XBTUSD": {"c": ["0.0"]}}}):
            with self.assertRaises(ValueError):
                prices.fetch_last_price()


if __name__ == "__main__":
    unittest.main()
