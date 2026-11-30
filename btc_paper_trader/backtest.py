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
- Optional trend filter: pass ``trend_ma_window=N`` to allow Plan A
  entries only when the previous bar's close is above its N-bar moving
  average. The average uses closes strictly before the current bar (the
  previous bar's close included), so there is no look-ahead. Before N
  prior closes exist the filter blocks Plan A (warm-up). Plan B is never
  filtered by it — a dip-buy is counter-trend by design.
- Optional regime filter: pass ``plan_b_regime_ma_window=N`` to allow
  Plan B entries only when the previous bar's close is above its N-bar
  moving average — dip-buys only in an uptrend regime, never while the
  wider trend is down. Same no-look-ahead rule and warm-up behaviour;
  Plan A is never filtered by it. Blocked dip-buys are counted in
  ``plan_b_blocked_by_regime``.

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
             max_notional_usd=500.0, fee_bps=0.0, trend_ma_window=None,
             plan_b_regime_ma_window=None):
    """Run the strategy over ``bars`` (chronological daily OHLC dicts)."""
    if len(bars) < 2:
        raise ValueError("backtest needs at least 2 bars")
    if trend_ma_window is not None:
        if (not isinstance(trend_ma_window, int)
                or isinstance(trend_ma_window, bool)
                or trend_ma_window < 2):
            raise ValueError(
                f"trend_ma_window must be an int >= 2 or None, "
                f"got {trend_ma_window!r}")
    if plan_b_regime_ma_window is not None:
        if (not isinstance(plan_b_regime_ma_window, int)
                or isinstance(plan_b_regime_ma_window, bool)
                or plan_b_regime_ma_window < 2):
            raise ValueError(
                f"plan_b_regime_ma_window must be an int >= 2 or None, "
                f"got {plan_b_regime_ma_window!r}")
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
    prior_closes = []  # closes of bars already processed (no look-ahead)
    trend_blocked = 0
    regime_blocked = 0
    for bar in bars:
        close = bar["close"]
        # --- trend filter: MA over prior closes only, incl. prev_close ---
        trend_ok = True
        if trend_ma_window is not None:
            if len(prior_closes) >= trend_ma_window:
                window = prior_closes[-trend_ma_window:]
                trend_ok = prev_close > sum(window) / len(window)
            else:
                trend_ok = False  # warm-up: not enough history to confirm
        # --- regime filter (Plan B only): same MA rule, own window ---
        regime_ok = True
        if plan_b_regime_ma_window is not None:
            if len(prior_closes) >= plan_b_regime_ma_window:
                window = prior_closes[-plan_b_regime_ma_window:]
                regime_ok = prev_close > sum(window) / len(window)
            else:
                regime_ok = False  # warm-up: dip-buys blocked until MA exists
        # --- entry check on the close (signal known at close) ---
        if strat.state == "FLAT":
            plan_a_setup = (prev_close is not None
                            and prev_close > plan["plan_a_breakout"]
                            and prev_close != strat.plan_a_close_used)
            if plan_a_setup and not trend_ok:
                trend_blocked += 1
            plan_b_setup = (
                not strat.plan_b_cancelled
                and ((plan["plan_b_zone_low"] <= close
                      <= plan["plan_b_zone_high"])
                     or (prev_close is not None
                         and prev_close > plan["plan_b_zone_high"]
                         and bar["low"] <= plan["plan_b_zone_high"])))
            if plan_b_setup and not regime_ok:
                regime_blocked += 1
            sig = strat.evaluate(close, prev_close, trend_ok=trend_ok,
                                 regime_ok=regime_ok)
            if sig["action"] in ("ENTER_A", "ENTER_B"):
                _open_position(close, sig["action"][-1])
            elif (not strat.plan_b_cancelled and prev_close is not None
                    and prev_close > plan["plan_b_zone_high"]
                    and bar["low"] <= plan["plan_b_zone_high"]):
                # Price dipped into the zone intraday: enter at first touch
                # (the top of the zone), the conservative entry price.
                sig = strat.evaluate(plan["plan_b_zone_high"], prev_close,
                                     trend_ok=trend_ok, regime_ok=regime_ok)
                if sig["action"] == "ENTER_B":
                    _open_position(plan["plan_b_zone_high"], "B")
                    # The bar's low printed after entry: same-bar stop check.
                    if acct.qty > 0 and bar["low"] <= strat.sl:
                        _exit_checks(bar)
        else:
            # --- exit check inside the bar: SL first (conservative) ---
            _exit_checks(bar)
        prev_close = close
        prior_closes.append(close)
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
        "trend_ma_window": trend_ma_window,
        "plan_a_blocked_by_trend": trend_blocked,
        "plan_b_regime_ma_window": plan_b_regime_ma_window,
        "plan_b_blocked_by_regime": regime_blocked,
        "round_trip_pnl": round_trips,
        "trade_log": list(acct.trades),
        "equity_curve": equity_curve,
    }
