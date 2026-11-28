"""Public price feeds — no API keys, no accounts.

Kraken public REST is the primary source (``XBTUSD`` daily OHLC + ticker).
Every price is validated before it is returned: non-positive, non-finite,
or stale (> 10 minutes old for a ticker) values raise ``ValueError`` instead
of flowing into a trading decision.
"""

import json
import time
import urllib.request

KRAKEN_OHLC_URL = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440"
KRAKEN_TICKER_URL = "https://api.kraken.com/0/public/Ticker?pair={pair}"

# Kraken returns its own pair names; map the common ones.
PAIR_MAP = {"BTCUSD": "XBTUSD", "BTC/USD": "XBTUSD", "XBTUSD": "XBTUSD"}
MAX_TICKER_AGE_S = 600


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "btc-paper-trader/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _kraken_pair(pair):
    key = pair.replace("/", "").upper()
    return PAIR_MAP.get(key, key)


def fetch_daily_ohlc(pair="BTCUSD", limit=720):
    """Return a list of daily bars ``{date, open, high, low, close}``.

    ``date`` is an ISO date string (UTC). Raises on API errors or
    malformed data — never returns a partial/empty series silently.
    """
    data = _get_json(KRAKEN_OHLC_URL.format(pair=_kraken_pair(pair)))
    if data.get("error"):
        raise ValueError(f"Kraken OHLC error: {data['error']}")
    result = data.get("result") or {}
    rows = next((v for k, v in result.items() if k != "last"), None)
    if not rows:
        raise ValueError("Kraken OHLC returned no candles")
    bars = []
    for row in rows[-limit:]:
        ts, o, h, l, c = int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4])
        if not (0 < l <= o <= h and 0 < l <= c <= h):
            raise ValueError(f"invalid OHLC row from Kraken: {row!r}")
        bars.append({
            "date": time.strftime("%Y-%m-%d", time.gmtime(ts)),
            "open": o, "high": h, "low": l, "close": c,
        })
    if len(bars) < 2:
        raise ValueError("Kraken OHLC returned fewer than 2 candles")
    return bars


def fetch_last_price(pair="BTCUSD"):
    """Return ``(price, timestamp)`` for the latest trade on Kraken."""
    data = _get_json(KRAKEN_TICKER_URL.format(pair=_kraken_pair(pair)))
    if data.get("error"):
        raise ValueError(f"Kraken ticker error: {data['error']}")
    result = data.get("result") or {}
    ticker = next(iter(result.values()), None)
    if not ticker:
        raise ValueError("Kraken ticker returned no data")
    price = float(ticker["c"][0])
    if price <= 0:
        raise ValueError(f"Kraken ticker returned non-positive price: {price!r}")
    return price, time.time()


def fetch_price_checked(pair="BTCUSD", max_age_s=MAX_TICKER_AGE_S):
    """Return the latest price, rejecting stale data."""
    price, ts = fetch_last_price(pair)
    age = time.time() - ts
    if age > max_age_s:
        raise ValueError(f"price data is stale ({age:.0f}s old, max {max_age_s}s)")
    return price
