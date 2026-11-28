"""Paper account: cash + position + trade history. No real money, no network.

Business-logic hygiene: quantities and prices are validated on entry.
Negative quantities, zero/negative prices, and buys that exceed available
cash are rejected instead of silently corrupting the ledger — the same
class of bug that pays out in real checkout / payment flows
(negative-quantity price tampering, client-side amount trust).
"""


class PaperAccount:
    def __init__(self, starting_balance):
        if starting_balance <= 0:
            raise ValueError("starting_balance must be positive")
        self.cash = float(starting_balance)
        self.qty = 0.0
        self.entry = None
        self.trades = []  # (side, qty, price, pnl)

    def buy(self, qty, price):
        if qty <= 0:
            raise ValueError(f"buy qty must be positive, got {qty!r}")
        if price <= 0:
            raise ValueError(f"buy price must be positive, got {price!r}")
        cost = qty * price
        if cost > self.cash:
            raise ValueError(
                f"insufficient cash: need {cost:.2f}, have {self.cash:.2f}")
        self.cash -= cost
        if self.qty == 0:
            self.entry = price
        else:  # average the entry (not used by this strategy, but safe)
            self.entry = (self.entry * self.qty + price * qty) / (self.qty + qty)
        self.qty = round(self.qty + qty, 8)
        self.trades.append(("BUY", qty, price, 0.0))

    def sell(self, qty, price):
        """Sell up to ``qty``; returns realised PnL (0.0 when flat)."""
        if qty <= 0:
            raise ValueError(f"sell qty must be positive, got {qty!r}")
        if price <= 0:
            raise ValueError(f"sell price must be positive, got {price!r}")
        qty = min(qty, self.qty)
        if qty <= 0:
            return 0.0
        pnl = qty * (price - self.entry) if self.entry else 0.0
        self.cash += qty * price
        self.qty = round(self.qty - qty, 8)
        if self.qty == 0:
            self.entry = None
        pnl = round(pnl, 2)
        self.trades.append(("SELL", qty, price, pnl))
        return pnl

    def equity(self, price):
        if price <= 0:
            raise ValueError(f"price must be positive, got {price!r}")
        return round(self.cash + self.qty * price, 2)
