"""Discounted cash flow and comparable-company valuation. Deterministic; no I/O.

DCF (end-of-year discounting, all money in the same unit, e.g. USD millions):
  Revenue_t   = Revenue_{t-1} * (1 + g_t)
  EBIT_t      = Revenue_t * operating_margin_t
  FCF_t       = EBIT_t * (1 - tax) + D&A_t - CapEx_t - dNWC_t
                D&A_t = Revenue_t * da_pct, CapEx_t = Revenue_t * capex_pct,
                dNWC_t = (Revenue_t - Revenue_{t-1}) * nwc_pct
  PV(FCF_t)   = FCF_t / (1 + WACC)^t
  TV          = FCF_N * (1 + g_terminal) / (WACC - g_terminal)      (Gordon growth)
  EV          = sum PV(FCF_t) + TV / (1 + WACC)^N
  Equity      = EV - net debt;  value/share = Equity / diluted shares
"""
from __future__ import annotations

import statistics

YEARS = 5


def _per_year(value, years: int) -> list[float]:
    values = list(value) if isinstance(value, (list, tuple)) else [value] * years
    if len(values) != years:
        raise ValueError(f"Expected {years} yearly values, got {len(values)}")
    return [float(v) for v in values]


def validate(a: dict) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). Rates are decimals (0.08 = 8%)."""
    errors, warnings = [], []
    if a["revenue"] <= 0:
        errors.append("Base revenue must be positive.")
    if a["shares"] <= 0:
        errors.append("Shares outstanding must be positive.")
    if not 0 < a["wacc"] < 0.5:
        errors.append("WACC must be between 0% and 50%.")
    if a["terminal_growth"] >= a["wacc"]:
        errors.append("Terminal growth must be below WACC, or the terminal value is infinite.")
    if not 0 <= a["tax_rate"] <= 0.6:
        errors.append("Tax rate must be between 0% and 60%.")
    for g in _per_year(a["growth"], YEARS):
        if not -0.9 <= g <= 2.0:
            errors.append("Yearly revenue growth must be between -90% and 200%.")
            break
    for m in _per_year(a["operating_margin"], YEARS):
        if not -1 <= m <= 1:
            errors.append("Operating margin must be between -100% and 100%.")
            break
    if a["terminal_growth"] > 0.04:
        warnings.append("Terminal growth above 4% implies the company outgrows the economy forever.")
    if a["wacc"] < 0.05:
        warnings.append("WACC below 5% is unusually low for an equity valuation.")
    return errors, warnings


def dcf(a: dict) -> dict:
    errors, warnings = validate(a)
    if errors:
        raise ValueError(" ".join(errors))
    growth = _per_year(a["growth"], YEARS)
    margin = _per_year(a["operating_margin"], YEARS)
    wacc, tg, tax = a["wacc"], a["terminal_growth"], a["tax_rate"]
    prev, rows, pv_sum = float(a["revenue"]), [], 0.0
    for t in range(1, YEARS + 1):
        revenue = prev * (1 + growth[t - 1])
        ebit = revenue * margin[t - 1]
        da, capex = revenue * a["da_pct"], revenue * a["capex_pct"]
        dnwc = (revenue - prev) * a["nwc_pct"]
        fcf = ebit * (1 - tax) + da - capex - dnwc
        discount = (1 + wacc) ** t
        pv_sum += fcf / discount
        rows.append({"year": t, "revenue": revenue, "growth": growth[t - 1], "ebit": ebit, "nopat": ebit * (1 - tax),
                     "da": da, "capex": capex, "change_nwc": dnwc, "fcf": fcf, "discount_factor": 1 / discount, "pv_fcf": fcf / discount})
        prev = revenue
    terminal = rows[-1]["fcf"] * (1 + tg) / (wacc - tg)
    pv_terminal = terminal / (1 + wacc) ** YEARS
    ev = pv_sum + pv_terminal
    equity = ev - a.get("net_debt", 0.0)
    per_share = equity / a["shares"]
    if ev > 0 and pv_terminal / ev > 0.75:
        warnings.append(f"Terminal value is {pv_terminal / ev:.0%} of enterprise value, so the result rests mostly on long-run assumptions.")
    if rows[-1]["fcf"] <= 0:
        warnings.append("Final-year free cash flow is not positive, so the terminal value is not meaningful.")
    return {"projection": rows, "pv_fcf_sum": pv_sum, "terminal_value": terminal, "pv_terminal_value": pv_terminal,
            "enterprise_value": ev, "equity_value": equity, "value_per_share": per_share, "warnings": warnings}


def sensitivity(a: dict, wacc_step: float = 0.01, growth_step: float = 0.005, size: int = 2) -> dict:
    waccs = [round(a["wacc"] + wacc_step * i, 6) for i in range(-size, size + 1)]
    growths = [round(a["terminal_growth"] + growth_step * i, 6) for i in range(-size, size + 1)]
    grid = []
    for w in waccs:
        row = []
        for g in growths:
            try:
                row.append(dcf({**a, "wacc": w, "terminal_growth": g})["value_per_share"] if w > 0 else None)
            except ValueError:
                row.append(None)
        grid.append(row)
    return {"wacc": waccs, "terminal_growth": growths, "value_per_share": grid}


def scenarios(a: dict, growth_shift: float = 0.03, margin_shift: float = 0.03) -> dict:
    out = {}
    for name, sign in (("bear", -1), ("base", 0), ("bull", 1)):
        b = {**a, "growth": [g + sign * growth_shift for g in _per_year(a["growth"], YEARS)],
             "operating_margin": [m + sign * margin_shift for m in _per_year(a["operating_margin"], YEARS)]}
        try:
            r = dcf(b)
            out[name] = {"value_per_share": r["value_per_share"], "enterprise_value": r["enterprise_value"],
                         "growth_shift": sign * growth_shift, "margin_shift": sign * margin_shift}
        except ValueError as exc:
            out[name] = {"error": str(exc)}
    return out


MULTIPLES = {"pe": "net_income", "ev_ebitda": "ebitda", "ev_revenue": "revenue"}


def comparable_valuation(target: dict, peers: list[dict]) -> dict:
    """Median peer multiple x target metric. P/E gives equity value directly; EV multiples subtract net debt."""
    out = {}
    for multiple, metric in MULTIPLES.items():
        values = [p[multiple] for p in peers if p.get(multiple) is not None and p[multiple] > 0]
        base = target.get(metric)
        if not values or base is None or base <= 0 or not target.get("shares"):
            out[multiple] = {"median": statistics.median(values) if values else None, "implied_price": None,
                             "peers_used": len(values), "note": "Not enough data"}
            continue
        median = statistics.median(values)
        implied = median * base
        equity = implied if multiple == "pe" else implied - (target.get("net_debt") or 0.0)
        out[multiple] = {"median": median, "implied_value": implied, "implied_price": equity / target["shares"], "peers_used": len(values)}
    return out
