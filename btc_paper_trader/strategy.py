"""Two-plan breakout / dip-buy state machine for BTC (or any pair).

Pure logic, no I/O. State: FLAT | LONG_A | LONG_B.

- FLAT: wait for a setup.
  Plan A = previous daily close above the breakout level.
  Plan B = price enters the dip zone.
  Plan B is cancelled if a daily close falls below ``plan_b_cancel_close_below``.
- LONG_*: hold the position, check stop-loss / TP1 (sell 50%, move stop to
  breakeven) / TP2 (close the rest).

``evaluate(price, last_daily_close)`` returns a dict with ``action`` one of:
WAIT | ENTER_A | ENTER_B | PLAN_B_CANCELLED | SL_HIT | TP1 | TP2 | HOLD

``evaluate(..., trend_ok=False)`` blocks Plan A (breakout) entries while
leaving Plan B (dip-buy) untouched: a breakout against the trend is a
classic false breakout, so the caller (the backtester) may gate Plan A on
e.g. price above its 50-day moving average. ``evaluate(...,
regime_ok=False)`` does the mirror image for Plan B: a dip-buy is only
taken when the regime filter says the wider trend is still up, so the
strategy stops catching falling knives in a downtrend. Both gates are
*caller* decisions — the state machine itself never computes a moving
average, so it stays pure and testable.

Design note (business-logic hygiene): the strategy never trusts a price it
did not validate — non-positive or non-finite prices raise ``ValueError``
instead of silently producing a trade signal. A price feed that can be
tampered with is a price feed that can drain an account.

Design note (config hygiene, from the ``hunt-api-misconfig`` pattern):
a plan is untrusted input until validated. ``validate_plan`` is an
allowlist — a plan dict must contain exactly the ten known keys, no more
and no fewer. This is the mass-assignment defence applied to config
files: a stray ``{"role": "admin"}``-style field in a plan JSON must fail
loudly instead of being silently ignored (or silently applied, which is
worse). ``PlanStrategy`` copies the validated plan, so later mutation of
the caller's dict cannot change a live strategy's levels.
"""

import math

FLAT, LONG_A, LONG_B = "FLAT", "LONG_A", "LONG_B"

_REQUIRED_KEYS = (
    "plan_a_breakout", "plan_a_sl", "plan_a_tp1", "plan_a_tp2",
    "plan_b_zone_low", "plan_b_zone_high", "plan_b_sl",
    "plan_b_tp1", "plan_b_tp2", "plan_b_cancel_close_below",
)


def validate_plan(plan):
    """Raise ValueError if the plan dict is incomplete or inconsistent.

    Allowlist: ``plan`` must be a dict with exactly the ten known keys.
    Unknown keys are rejected (mass-assignment defence — see module
    docstring), missing keys are rejected, and every value must be a
    positive finite number satisfying the level orderings below.
    """
    if not isinstance(plan, dict):
        raise ValueError(f"plan must be a dict, got {type(plan).__name__}")
    unknown = [k for k in plan if k not in _REQUIRED_KEYS]
    if unknown:
        raise ValueError(f"plan has unknown keys: {unknown}")
    missing = [k for k in _REQUIRED_KEYS if k not in plan]
    if missing:
        raise ValueError(f"plan is missing keys: {missing}")
    for k in _REQUIRED_KEYS:
        v = plan[k]
        if not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise ValueError(f"plan[{k!r}] must be a positive finite number, got {v!r}")
    if not plan["plan_a_sl"] < plan["plan_a_breakout"] < plan["plan_a_tp1"] < plan["plan_a_tp2"]:
        raise ValueError("plan A must satisfy: sl < breakout < tp1 < tp2")
    if not plan["plan_b_sl"] < plan["plan_b_zone_low"] <= plan["plan_b_zone_high"] < plan["plan_b_tp1"] < plan["plan_b_tp2"]:
        raise ValueError("plan B must satisfy: sl < zone_low <= zone_high < tp1 < tp2")
    if not plan["plan_b_sl"] < plan["plan_b_cancel_close_below"] <= plan["plan_b_zone_high"]:
        raise ValueError("plan_b_cancel_close_below must be above the stop "
                         "and at or below the top of the dip zone")


class PlanStrategy:
    """Breakout (A) + dip-buy (B) strategy with SL / TP1 / TP2 management."""

    def __init__(self, plan):
        validate_plan(plan)
        self.plan = dict(plan)
        self.state = FLAT
        self.entry = None
        self.sl = None
        self.tp1 = None
        self.tp2 = None
        self.tp1_done = False
        self.plan_b_cancelled = False
        # Daily close that already triggered Plan A: one Plan A entry per
        # daily candle, so a TP2/SL exit cannot re-enter on the same signal.
        self.plan_a_close_used = None

    def use_plan(self, plan):
        """Swap the active plan — only while FLAT.

        A backtester with regime-dependent levels calls this when the
        regime changes and no position is open. Swapping mid-position
        would silently rewrite the open trade's SL/TP, so it raises
        ``ValueError`` instead. The new plan is validated (allowlist +
        level orderings) before it replaces the old one. The sticky
        ``plan_b_cancelled`` flag survives a swap — a cancelled Plan B
        stays cancelled for the rest of the run — but the cancel
        threshold itself is always read from the currently active plan.
        """
        if self.state != FLAT:
            raise ValueError(
                f"cannot swap plans while {self.state}: SL/TP of the open "
                "position belong to the entry plan")
        validate_plan(plan)
        self.plan = dict(plan)

    def _enter(self, plan_letter, price, daily_close=None):
        p = self.plan
        if plan_letter == "A":
            self.state, self.sl = LONG_A, p["plan_a_sl"]
            self.tp1, self.tp2 = p["plan_a_tp1"], p["plan_a_tp2"]
            self.plan_a_close_used = daily_close
        else:
            self.state, self.sl = LONG_B, p["plan_b_sl"]
            self.tp1, self.tp2 = p["plan_b_tp1"], p["plan_b_tp2"]
        self.entry, self.tp1_done = price, False
        return {"action": f"ENTER_{plan_letter}", "price": price, "sl": self.sl,
                "tp1": self.tp1, "tp2": self.tp2}

    def evaluate(self, price, last_daily_close, trend_ok=True, regime_ok=True):
        """Evaluate one price tick against the last daily close.

        ``price`` must be a positive finite number; ``last_daily_close`` may
        be ``None`` when no daily close is known yet. ``trend_ok`` gates
        Plan A only: pass ``False`` to block breakout entries while the
        trend filter says no (e.g. close below its moving average).
        ``regime_ok`` gates Plan B only: pass ``False`` to block dip-buy
        entries while the regime filter says the wider trend is down.
        """
        if not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0:
            raise ValueError(f"price must be a positive finite number, got {price!r}")
        if last_daily_close is not None:
            if (not isinstance(last_daily_close, (int, float))
                    or not math.isfinite(last_daily_close)
                    or last_daily_close <= 0):
                raise ValueError(
                    f"last_daily_close must be a positive finite number or None, "
                    f"got {last_daily_close!r}")

        p = self.plan

        # --- open position: check SL / TP first ---
        if self.state in (LONG_A, LONG_B):
            if price <= self.sl:
                out = {"action": "SL_HIT", "price": price, "entry": self.entry,
                       "plan": self.state[-1]}
                self.state, self.entry = FLAT, None
                return out
            if not self.tp1_done and price >= self.tp1:
                self.tp1_done = True
                self.sl = self.entry  # move stop to breakeven
                return {"action": "TP1", "price": price, "entry": self.entry,
                        "plan": self.state[-1], "new_sl": self.sl}
            if self.tp1_done and price >= self.tp2:
                out = {"action": "TP2", "price": price, "entry": self.entry,
                       "plan": self.state[-1]}
                self.state, self.entry = FLAT, None
                return out
            return {"action": "HOLD", "price": price, "plan": self.state[-1],
                    "sl": self.sl, "tp1": self.tp1, "tp2": self.tp2,
                    "tp1_done": self.tp1_done}

        # --- flat: look for a setup ---
        if last_daily_close is not None and not self.plan_b_cancelled:
            if last_daily_close < p["plan_b_cancel_close_below"]:
                self.plan_b_cancelled = True
                return {"action": "PLAN_B_CANCELLED",
                        "daily_close": last_daily_close}
        if (last_daily_close is not None
                and last_daily_close > p["plan_a_breakout"]
                and last_daily_close != self.plan_a_close_used
                and trend_ok):
            return self._enter("A", price, last_daily_close)
        if (not self.plan_b_cancelled
                and p["plan_b_zone_low"] <= price <= p["plan_b_zone_high"]
                and regime_ok):
            return self._enter("B", price)
        return {"action": "WAIT", "price": price,
                "daily_close": last_daily_close}
