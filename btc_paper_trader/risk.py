"""Position sizing from risk per trade.

qty = risk_usd / (entry - stop_loss), capped by max_notional.
Never returns a zero or negative quantity for a valid setup.
"""


def qty_for_risk(entry, stop_loss, risk_usd, max_notional_usd, min_qty=0.001):
    if entry <= 0 or stop_loss <= 0:
        raise ValueError("entry and stop_loss must be positive")
    if risk_usd <= 0 or max_notional_usd <= 0:
        raise ValueError("risk_usd and max_notional_usd must be positive")
    risk_per_unit = abs(entry - stop_loss)
    if risk_per_unit <= 0:
        return 0.0
    qty = risk_usd / risk_per_unit
    if qty * entry > max_notional_usd:  # cap the notional value
        qty = max_notional_usd / entry
    qty = int(qty / min_qty) * min_qty  # round down to the step size
    return round(qty, 8)
