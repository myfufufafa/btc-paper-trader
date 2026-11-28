"""Backtest the two-plan strategy over daily OHLC bars.

Method (documented, so the result is reproducible and its limits are clear):

- One bar = one day: ``{"date", "open", "high", "low", "close"}``.
- Plan A triggers on the *previous* bar's close (daily close above breakout).
- Plan B triggers when the bar's low enters the dip zone.
- Within a bar, exits are checked conservatively: stop-loss first, then TP1,
  then TP2 — a bar that hits both SL and TP is scored as an SL hit, because
  the order inside the bar is unknown. This understates, never overstates,
  performance.
- Entries use the bar's close (the price at which the signal is known).
- No fees are charged by default; pass ``fee_bps`` to model them.

Returns a dict with trades, equity curve, and summary stats
(total return, win rate, max drawdown, number of trades).
"""

from .paper import PaperAccount
from .risk import qty_for_risk
from .strategy import FLAT, PlanStrategy


def _check_bar(bar):
    for key in ("date", "open", "high", "low", "close"):
        if key not in bar:
            raise ValueError(f"bar is missing {key!r}: {bar!r}")
    if not (0 < bar["low"] <= bar["open"] <= bar["high"]
            and 0 < bar["low"] <= bar["close"] <= bar["high"]):
        raise ValueError(f"bar has inconsistent OHLC values: {bar!r}")


def backtest(bars, plan, starting_balance=1000.0, risk_usd=50.0,
             max_notional_usd=500.0, fee_bps=0.0):
    """Run the strategy over ``bars`` (chronological daily OHLC dicts)."""
    if len(bars) < 2:
        raise ValueError("backtest needs at least 2 bars")
    for bar in bars:
        _check_bar(bar)

    strat = PlanStrategy(plan)
    acct = PaperAccount(starting_balance)
    equity_curve = []
    peak = starting_balance
    max_dd = 0.0
    round_trips = []  # realised PnL per completed position
    position_pnl = 0.0  # realised PnL of the currently open position

    def _fee(notional):
        return notional * fee_bps / 10000.0

    def _open_position(price, plan_letter):
        nonlocal position_pnl
        position_pnl = 0.0
        qty = qty_for_risk(price, strat.sl, risk_usd, max_notional_usd)
        if qty <= 0:
            # Sizing failed (degenerate risk): unwind the strategy state so
            # we never hold a "position" with no paper trade behind it.
            strat.state, strat.entry = FLAT, None
            return
        acct.buy(qty, price)
        acct.cash -= _fee(qty * price)

    def _close_fraction(fraction, price):
        nonlocal position_pnl
        qty = round(acct.qty * fraction, 8)
        if qty <= 0:
            return 0.0
        pnl = acct.sell(qty, price)
        acct.cash -= _fee(qty * price)
        position_pnl += pnl
        return pnl

    def _finish_position():
        nonlocal position_pnl
        round_trips.append(round(position_pnl, 2))
        position_pnl = 0.0

    def _exit_checks(bar):
        """Apply the bar's range to an open position: SL first, then TP1/TP2."""
        if bar["low"] <= strat.sl:
            _close_fraction(1.0, strat.sl)
            strat.evaluate(strat.sl, prev_close)  # advance state to FLAT
            if acct.qty == 0:
                _finish_position()
        elif not strat.tp1_done and bar["high"] >= strat.tp1:
            _close_fraction(0.5, strat.tp1)
            strat.evaluate(strat.tp1, prev_close)  # TP1: SL -> breakeven
        elif strat.tp1_done and bar["high"] >= strat.tp2:
            _close_fraction(1.0, strat.tp2)
            strat.evaluate(strat.tp2, prev_close)  # advance state to FLAT
            if acct.qty == 0:
                _finish_position()

    prev_close = None
    for bar in bars:
        close = bar["close"]
        # --- entry check on the close (signal known at close) ---
        if strat.state == "FLAT":
            sig = strat.evaluate(close, prev_close)
            if sig["action"] in ("ENTER_A", "ENTER_B"):
                _open_position(close, sig["action"][-1])
            elif (not strat.plan_b_cancelled and prev_close is not None
                    and prev_close > plan["plan_b_zone_high"]
                    and bar["low"] <= plan["plan_b_zone_high"]):
                # Price dipped into the zone intraday: enter at first touch
                # (the top of the zone), the conservative entry price.
                sig = strat.evaluate(plan["plan_b_zone_high"], prev_close)
                if sig["action"] == "ENTER_B":
                    _open_position(plan["plan_b_zone_high"], "B")
                    # The bar's low printed after entry: same-bar stop check.
                    if acct.qty > 0 and bar["low"] <= strat.sl:
                        _exit_checks(bar)
        else:
            # --- exit check inside the bar: SL first (conservative) ---
            _exit_checks(bar)
        prev_close = close
        equity = acct.equity(close)
        equity_curve.append({"date": bar["date"], "equity": equity})
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)

    # Close any open position at the last close for a fair final equity.
    if acct.qty:
        _close_fraction(1.0, bars[-1]["close"])
        _finish_position()
        equity_curve[-1]["equity"] = acct.equity(bars[-1]["close"])

    wins = sum(1 for p in round_trips if p > 0)
    total_return = (acct.equity(bars[-1]["close"]) - starting_balance) / starting_balance
    return {
        "starting_balance": starting_balance,
        "final_equity": acct.equity(bars[-1]["close"]),
        "total_return_pct": round(total_return * 100, 2),
        "trades": len(round_trips),
        "wins": wins,
        "win_rate_pct": round(100.0 * wins / len(round_trips), 1) if round_trips else 0.0,
        "max_drawdown_pct": round(max_dd * 100, 2),
        "round_trip_pnl": round_trips,
        "trade_log": list(acct.trades),
        "equity_curve": equity_curve,
    }
