#!/usr/bin/env python3
"""Pre-registered out-of-sample protocol for Plan B regime gates.

Split (decided BEFORE looking at any result):
  in-sample     bars 0..89   (2026-06-02 .. 2026-08-30)
  out-of-sample bars 90..179 (2026-08-31 .. 2026-11-28)

Window returns are sliced from ONE full-sample run's equity curve
(same method as v0.3.0): in-sample = equity[89]/1000 - 1,
out-of-sample = equity[179]/equity[89] - 1. A fresh backtest per
window would restart at $1000 AND re-impose the 50-bar MA warm-up,
leaving too few trades to judge anything — that was tried first on
2026-12-01 and discarded for exactly that reason.

Baseline: trend filter MA-50 on Plan A, NO regime gate on Plan B.
Candidates (all keep trend MA-50):
  slope    -- Plan B only when MA-50 is not falling over the last 10 bars
  distance -- Plan B blocked only when the prev close is >3% below MA-50

Win criterion (also pre-registered): a gate is an improvement ONLY if it
beats the baseline total return on BOTH the in-sample and the
out-of-sample window. Anything else stays an optional flag and is NOT
claimed as an improvement. Full-sample numbers are reported for
reference only — they were not part of the decision.

    python3 scripts/regime_protocol.py [--csv data/btc_daily.csv]
"""
import csv
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.backtest import backtest

PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}

CONFIGS = [
    ("baseline (A50, no gate)", dict(trend_ma_window=50)),
    ("slope MA-50/10", dict(trend_ma_window=50,
                            plan_b_regime_ma_window=50,
                            plan_b_regime_mode="slope",
                            plan_b_regime_slope_bars=10)),
    ("distance MA-50/3%", dict(trend_ma_window=50,
                               plan_b_regime_ma_window=50,
                               plan_b_regime_mode="distance",
                               plan_b_regime_distance_pct=3.0)),
    ("binary MA-50 (v0.3.0)", dict(trend_ma_window=50,
                                   plan_b_regime_ma_window=50)),
]


def load_csv(path):
    bars = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            bars.append({
                "date": row["date"],
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"]),
            })
    return bars


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/btc_daily.csv"
    if len(sys.argv) > 2 and sys.argv[1] == "--csv":
        path = sys.argv[2]
    bars = load_csv(path)
    assert len(bars) == 180, f"expected 180 bars, got {len(bars)}"
    results = {}
    print(f"period: {bars[0]['date']} .. {bars[-1]['date']} "
          f"({len(bars)} daily bars)")
    for name, cfg in CONFIGS:
        r = backtest(bars, PLAN, **cfg)
        curve = r["equity_curve"]
        eq_split = curve[89]["equity"]
        is_ret = (eq_split - 1000.0) / 1000.0 * 100
        oos_ret = (r["final_equity"] - eq_split) / eq_split * 100
        results[name] = {"is": is_ret, "oos": oos_ret, "full": r}
        print(f"\n{name}")
        print(f"  in-sample:     {is_ret:+.2f}%  (equity ${eq_split:,.2f} at bar 90)")
        print(f"  out-of-sample: {oos_ret:+.2f}%  (equity ${eq_split:,.2f} -> "
              f"${r['final_equity']:,.2f})")
        print(f"  full sample:   {r['total_return_pct']:+.2f}% "
              f"({r['trades']} trades, {r['wins']} wins, "
              f"DD {r['max_drawdown_pct']:.1f}%, "
              f"B blocked {r['plan_b_blocked_by_regime']})")
    base = results["baseline (A50, no gate)"]
    print("\nverdict (beats baseline on BOTH in-sample AND out-of-sample?):")
    verdicts = {}
    for name in ("slope MA-50/10", "distance MA-50/3%",
                 "binary MA-50 (v0.3.0)"):
        r = results[name]
        wins = (r["is"] > base["is"] and r["oos"] > base["oos"])
        verdicts[name] = wins
        print(f"  {name}: {'IMPROVEMENT' if wins else 'NO — stays optional flag'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
