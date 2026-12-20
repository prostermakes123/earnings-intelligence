"""Portfolio accounting. Deterministic; no I/O.

Cost basis: AVERAGE COST. A buy adds quantity*price + fees to the position's cost; a sell removes
(cost / quantity) * shares sold and books realized P/L = net proceeds - removed cost. Splits multiply
the share count and leave total cost unchanged. All ledger math uses Decimal.

Returns:
- Time-weighted (TWR): daily returns r_t = (V_t - V_{t-1} - F_t) / (V_{t-1} + max(F_t, 0)), chained.
  V is valued with raw (unadjusted) closes, so splits and dividends must be recorded as transactions.
- Money-weighted (MWR): annualized internal rate of return (XIRR) of the external cash flows plus the
  ending value.
External flows F: deposits/withdrawals when the ledger tracks cash (any deposit or withdrawal recorded);
otherwise buys count as inflows and sell proceeds and dividends as outflows.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

ZERO = Decimal("0")
KINDS = {"buy", "sell", "dividend", "split", "deposit", "withdrawal"}


def D(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value or 0))


@dataclass
class Position:
    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    realized: Decimal = ZERO
    dividends: Decimal = ZERO
    first_buy: date | None = None

    @property
    def avg_cost(self) -> Decimal | None:
        return self.cost / self.quantity if self.quantity else None


@dataclass
class Ledger:
    positions: dict[str, Position] = field(default_factory=lambda: defaultdict(Position))
    cash: Decimal = ZERO
    deposits: Decimal = ZERO
    withdrawals: Decimal = ZERO
    bought: Decimal = ZERO   # total buy cost incl. fees
    fees: Decimal = ZERO
    dividends: Decimal = ZERO
    tracks_cash: bool = False


def apply(ledger: Ledger, tx: dict) -> None:
    """Apply one transaction (dict with kind, ticker, quantity, price, amount, fees, trade_date)."""
    kind = tx["kind"]
    fees = D(tx.get("fees"))
    ticker = (tx.get("ticker") or "").upper()
    ledger.fees += fees
    if kind == "buy":
        qty, price = D(tx["quantity"]), D(tx["price"])
        pos = ledger.positions[ticker]
        total = qty * price + fees
        pos.quantity += qty
        pos.cost += total
        pos.first_buy = pos.first_buy or tx["trade_date"]
        ledger.cash -= total
        ledger.bought += total
    elif kind == "sell":
        qty, price = D(tx["quantity"]), D(tx["price"])
        pos = ledger.positions[ticker]
        if qty > pos.quantity + Decimal("1e-9"):
            raise ValueError(f"Sell of {qty} {ticker} on {tx['trade_date']} exceeds the {pos.quantity} shares held")
        removed = pos.cost * qty / pos.quantity
        proceeds = qty * price - fees
        pos.realized += proceeds - removed
        pos.cost -= removed
        pos.quantity -= qty
        if abs(pos.quantity) < Decimal("1e-9"):
            pos.quantity, pos.cost = ZERO, ZERO
        ledger.cash += proceeds
    elif kind == "dividend":
        amount = D(tx["amount"]) - fees
        ledger.dividends += amount
        if ticker:
            ledger.positions[ticker].dividends += amount
        ledger.cash += amount
    elif kind == "split":
        ratio = D(tx["quantity"])
        if ratio <= 0:
            raise ValueError("Split ratio must be positive")
        ledger.positions[ticker].quantity *= ratio
    elif kind == "deposit":
        ledger.cash += D(tx["amount"]) - fees
        ledger.deposits += D(tx["amount"]) - fees
        ledger.tracks_cash = True
    elif kind == "withdrawal":
        ledger.cash -= D(tx["amount"]) + fees
        ledger.withdrawals += D(tx["amount"]) + fees
        ledger.tracks_cash = True
    else:
        raise ValueError(f"Unknown transaction kind {kind!r}")


def sort_key(tx: dict):
    return (tx["trade_date"], tx.get("id") or 0)


def build_ledger(transactions: list[dict]) -> Ledger:
    ledger = Ledger()
    for tx in sorted(transactions, key=sort_key):
        apply(ledger, tx)
    return ledger


def holdings(ledger: Ledger, prices: dict[str, dict]) -> dict:
    """prices: ticker -> {"price", "previous_close"} (floats or None)."""
    rows = []
    for ticker, pos in sorted(ledger.positions.items()):
        if not pos.quantity and not pos.realized and not pos.dividends:
            continue
        quote = prices.get(ticker) or {}
        price = quote.get("price")
        value = pos.quantity * D(price) if price is not None else None
        prev = quote.get("previous_close")
        rows.append({
            "ticker": ticker, "quantity": float(pos.quantity),
            "avg_cost": float(pos.avg_cost) if pos.avg_cost is not None else None,
            "cost_basis": float(pos.cost), "price": price, "market_value": float(value) if value is not None else None,
            "unrealized": float(value - pos.cost) if value is not None and pos.quantity else (0.0 if not pos.quantity else None),
            "unrealized_pct": float((value - pos.cost) / pos.cost) if value is not None and pos.cost else None,
            "realized": float(pos.realized), "dividends": float(pos.dividends),
            "day_change": float(pos.quantity * (D(price) - D(prev))) if price is not None and prev is not None and pos.quantity else None,
            "open": bool(pos.quantity),
        })
    open_rows = [r for r in rows if r["open"]]
    priced = all(r["market_value"] is not None for r in open_rows)
    holdings_value = sum(r["market_value"] or 0.0 for r in open_rows)
    cash = float(ledger.cash) if ledger.tracks_cash else 0.0
    total = holdings_value + cash
    for r in rows:
        r["weight"] = r["market_value"] / total if r["open"] and r["market_value"] is not None and total else None
    unrealized = sum(r["unrealized"] or 0.0 for r in open_rows)
    realized = sum(r["realized"] for r in rows)
    dividends = float(ledger.dividends)
    if ledger.tracks_cash:
        invested = float(ledger.deposits - ledger.withdrawals)
        gain = total - invested
        basis_label = "net deposits"
    else:
        invested = float(ledger.bought)
        gain = unrealized + realized + dividends
        basis_label = "total amount bought"
    day = [r["day_change"] for r in open_rows]
    day_change = sum(day) if day and all(d is not None for d in day) else None
    prior = total - day_change if day_change is not None else None
    return {
        "holdings": rows,
        "summary": {
            "holdings_value": holdings_value, "cash": cash if ledger.tracks_cash else None, "total_value": total,
            "unrealized": unrealized, "realized": realized, "dividends": dividends, "fees": float(ledger.fees),
            "total_gain": gain, "invested": invested, "return_basis": basis_label,
            "total_return_pct": gain / invested if invested > 0 else None,
            "day_change": day_change, "day_change_pct": day_change / prior if day_change is not None and prior else None,
            "priced": priced, "tracks_cash": ledger.tracks_cash,
        },
    }


def external_flow(tx: dict, tracks_cash: bool) -> float:
    """Investor money into (+) or out of (-) the portfolio for return calculations."""
    kind, fees = tx["kind"], float(D(tx.get("fees")))
    if tracks_cash:
        if kind == "deposit":
            return float(D(tx["amount"])) - fees
        if kind == "withdrawal":
            return -(float(D(tx["amount"])) + fees)
        return 0.0
    if kind == "buy":
        return float(D(tx["quantity"]) * D(tx["price"])) + fees
    if kind == "sell":
        return -(float(D(tx["quantity"]) * D(tx["price"])) - fees)
    if kind == "dividend":
        return -(float(D(tx["amount"])) - fees)
    return 0.0


def valuation_series(transactions: list[dict], closes: dict[str, dict[str, float]], days: list[str]) -> list[dict]:
    """Daily portfolio value and external flow on each trading day in `days` (ISO dates, ascending).
    closes: ticker -> {iso_date: raw close}. Transactions dated on a non-trading day count on the next one."""
    txs = sorted(transactions, key=sort_key)
    tracks_cash = any(t["kind"] in ("deposit", "withdrawal") for t in txs)
    ledger, i, out = Ledger(), 0, []
    last_close: dict[str, float] = {}
    for day in days:
        flow = 0.0
        while i < len(txs) and txs[i]["trade_date"].isoformat() <= day:
            apply(ledger, txs[i])
            flow += external_flow(txs[i], tracks_cash)
            i += 1
        value, missing = 0.0, []
        for ticker, pos in ledger.positions.items():
            if not pos.quantity:
                continue
            close = closes.get(ticker, {}).get(day)
            if close is not None:
                last_close[ticker] = close
            if ticker not in last_close:
                missing.append(ticker)
                continue
            value += float(pos.quantity) * last_close[ticker]
        if tracks_cash:
            value += float(ledger.cash)
        out.append({"date": day, "value": value, "flow": flow, "missing": missing})
    return out


def time_weighted_return(series: list[dict]) -> tuple[float | None, list[dict]]:
    """Chain daily returns. Returns (total TWR, [{date, cumulative}]) starting from the first funded day."""
    growth, curve, prev = 1.0, [], None
    for point in series:
        if prev is None:
            if point["value"] > 0:
                prev = point["value"]
                curve.append({"date": point["date"], "cumulative": 0.0})
            continue
        base = prev + max(point["flow"], 0.0)
        r = (point["value"] - prev - point["flow"]) / base if base > 0 else 0.0
        growth *= 1 + r
        curve.append({"date": point["date"], "cumulative": growth - 1})
        prev = point["value"]
    return (growth - 1 if curve else None), curve


def xirr(flows: list[tuple[date, float]]) -> float | None:
    """Annualized IRR; flows from the investor's view (contributions negative, ending value positive)."""
    if not flows or not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)

    def npv(rate: float) -> float:
        return sum(a / (1 + rate) ** ((d - t0).days / 365.0) for d, a in flows)

    lo, hi = -0.9999, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):  # bisection: robust and deterministic
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def money_weighted_return(transactions: list[dict], end_value: float, end_date: date) -> float | None:
    tracks_cash = any(t["kind"] in ("deposit", "withdrawal") for t in transactions)
    flows = [(t["trade_date"], -external_flow(t, tracks_cash)) for t in transactions if external_flow(t, tracks_cash)]
    return xirr(flows + [(end_date, end_value)])
