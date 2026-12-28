"""Listed option chains from Yahoo Finance: real bid, ask, volume and open interest for simulated paper fills.

Nothing is modelled or synthesized here. A contract without a two-sided quote, or a chain whose snapshot is older
than the agent's limit, cannot be traded; the caller gets an error instead of a price.
OCC symbols: underlying + YYMMDD + C/P + strike x 1000 (8 digits), e.g. AAPL261228C00335000.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

import httpx

OCC = re.compile(r"^([A-Z][A-Z.\-]{0,9})(\d{6})([CP])(\d{8})$")
CHAIN_TTL = 60  # seconds
_lock = threading.Lock()
_state: dict = {"client": None, "crumb": None, "last": 0.0}
_cache: dict[tuple, tuple[float, dict]] = {}


class OptionDataError(Exception):
    pass


def parse_occ(symbol: str) -> dict | None:
    m = OCC.match(symbol or "")
    if not m:
        return None
    u, ymd, cp, k = m.groups()
    return {"underlying": u, "expiry": date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:])), "right": "call" if cp == "C" else "put",
            "strike": int(k) / 1000}


def occ_symbol(underlying: str, expiry: date, right: str, strike: float) -> str:
    return f"{underlying}{expiry:%y%m%d}{'C' if right == 'call' else 'P'}{int(round(strike * 1000)):08d}"


def is_option(symbol: str) -> bool:
    return parse_occ(symbol) is not None


def _iso(ts) -> str | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z") if ts else None


def _get(underlying: str, expiry_ts: int | None) -> dict:
    """One chain request. Yahoo's options endpoint needs a session cookie and crumb."""
    with _lock:
        for attempt in range(2):
            if _state["client"] is None or _state["crumb"] is None:
                c = httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
                try:
                    c.get("https://fc.yahoo.com")
                except httpx.HTTPError:
                    pass  # the cookie is set even though this host answers 404
                crumb = c.get("https://query2.finance.yahoo.com/v1/test/getcrumb")
                if crumb.status_code != 200 or not crumb.text or "<" in crumb.text:
                    raise OptionDataError(f"Yahoo options session unavailable (HTTP {crumb.status_code})")
                _state["client"], _state["crumb"] = c, crumb.text.strip()
            gap = time.time() - _state["last"]
            if gap < 0.3:
                time.sleep(0.3 - gap)
            _state["last"] = time.time()
            params = {"crumb": _state["crumb"], **({"date": expiry_ts} if expiry_ts else {})}
            r = _state["client"].get(f"https://query2.finance.yahoo.com/v7/finance/options/{underlying}", params=params)
            if r.status_code == 401 and not attempt:
                _state["client"], _state["crumb"] = None, None
                continue
            if r.status_code != 200:
                raise OptionDataError(f"Yahoo options returned HTTP {r.status_code} for {underlying}")
            res = (r.json().get("optionChain") or {}).get("result") or []
            if not res:
                raise OptionDataError(f"No listed options for {underlying}")
            return res[0]
    raise OptionDataError("Yahoo options unavailable")


def _contract(c: dict, expiry: date, right: str) -> dict:
    num = lambda k: float(c[k]) if c.get(k) is not None else None  # noqa: E731
    return {"symbol": c.get("contractSymbol"), "right": right, "expiry": expiry.isoformat(), "strike": num("strike"), "bid": num("bid"),
            "ask": num("ask"), "last": num("lastPrice"), "volume": int(c.get("volume") or 0), "open_interest": int(c.get("openInterest") or 0),
            "iv": num("impliedVolatility"), "last_trade": _iso(c.get("lastTradeDate"))}


def chain(underlying: str, expiry: date | None = None) -> dict:
    """The chain for one expiry (default: the nearest), cached for a minute."""
    key = (underlying, expiry)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CHAIN_TTL:
        return hit[1]
    ts = None
    if expiry is not None:
        head = chain(underlying)
        ts = next((t for t, d in zip(head["expiration_ts"], head["expirations"]) if d == expiry.isoformat()), None)
        if ts is None:
            raise OptionDataError(f"{underlying} has no {expiry} expiry")
    r = _get(underlying, ts)
    q = r.get("quote") or {}
    exps = [datetime.fromtimestamp(t, tz=timezone.utc).date() for t in r.get("expirationDates") or []]
    opts = (r.get("options") or [{}])[0]
    exp = datetime.fromtimestamp(opts["expirationDate"], tz=timezone.utc).date() if opts.get("expirationDate") else (expiry or (exps[0] if exps else None))
    out = {"underlying": underlying, "spot": q.get("regularMarketPrice"), "quote_time": _iso(q.get("regularMarketTime")),
           "fetched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "expirations": [d.isoformat() for d in exps],
           "expiration_ts": list(r.get("expirationDates") or []), "expiry": exp.isoformat() if exp else None,
           "calls": [_contract(c, exp, "call") for c in opts.get("calls") or []], "puts": [_contract(c, exp, "put") for c in opts.get("puts") or []]}
    _cache[key] = (time.time(), out)
    return out


def quote(symbol: str) -> dict:
    """A tradeable quote for one contract, in the shape the paper engine uses ({price, as_of, ...}), or {"error"}."""
    p = parse_occ(symbol)
    if p is None:
        return {"error": f"{symbol} is not an option symbol"}
    try:
        ch = chain(p["underlying"], p["expiry"])
    except Exception as exc:
        return {"error": f"Option chain unavailable ({exc})"}
    rows = ch["calls"] if p["right"] == "call" else ch["puts"]
    c = next((x for x in rows if x["symbol"] == symbol), None) or next((x for x in rows if x["strike"] == p["strike"]), None)
    if c is None:
        return {"error": f"{symbol} is not listed in the current chain"}
    bid, ask = c["bid"], c["ask"]
    if ask is None or ask <= 0 or bid is None or bid < 0:
        return {"error": "No two-sided quote for this contract", **c, "spot": ch["spot"]}
    mid = (bid + ask) / 2 if bid > 0 else ask / 2  # no bid: mark at half the ask, never at the ask
    return {**c, "price": mid, "as_of": ch["quote_time"], "spot": ch["spot"], "underlying": p["underlying"]}


def spread_pct(c: dict) -> float | None:
    if not c.get("ask") or c.get("bid") is None or c["ask"] <= 0:
        return None
    mid = (c["ask"] + c["bid"]) / 2
    return (c["ask"] - c["bid"]) / mid if mid > 0 else None


def liquid(c: dict, s: dict) -> str | None:
    """Why a contract fails the liquidity rules, or None."""
    sp = spread_pct(c)
    if not c.get("bid") or c["bid"] <= 0 or not c.get("ask"):
        return "no bid"
    if sp is None or sp > s["option_max_spread_pct"]:
        return f"spread {sp:.0%} above {s['option_max_spread_pct']:.0%}" if sp is not None else "no spread"
    if c["open_interest"] < s["option_min_open_interest"]:
        return f"open interest {c['open_interest']} below {s['option_min_open_interest']}"
    if c["volume"] < s["option_min_volume"]:
        return f"volume today {c['volume']} below {s['option_min_volume']}"
    return None


def pick_expiry(underlying: str, today: date, s: dict, on_or_after: date | None = None) -> date | None:
    exps = [date.fromisoformat(d) for d in chain(underlying)["expirations"]]
    if on_or_after is not None:  # an earnings play: the first expiry after the event, within the allowed range
        later = [d for d in exps if d >= on_or_after and (d - today).days <= s["option_max_dte"]]
        return later[0] if later else None
    ok = [d for d in exps if s["option_min_dte"] <= (d - today).days <= s["option_max_dte"]]
    return min(ok, key=lambda d: abs((d - today).days - s["option_target_dte"])) if ok else None


def pick_contract(underlying: str, right: str, today: date, s: dict, on_or_after: date | None = None) -> tuple[dict | None, str]:
    """The liquid, near-the-money contract closest to the target expiry. Returns (contract, why-not)."""
    try:
        exp = pick_expiry(underlying, today, s, on_or_after)
        if exp is None:
            return None, "no expiry in the allowed range"
        ch = chain(underlying, exp)
    except Exception as exc:
        return None, f"option chain unavailable ({exc})"
    spot = ch["spot"]
    if not spot:
        return None, "no underlying price in the chain"
    rows = ch["calls"] if right == "call" else ch["puts"]
    lo, hi = (spot * 0.98, spot * (1 + s["option_max_otm_pct"])) if right == "call" else (spot * (1 - s["option_max_otm_pct"]), spot * 1.02)
    near = [c for c in rows if c["strike"] and lo <= c["strike"] <= hi]
    if not near:
        return None, "no strikes near the money"
    reasons = {}
    good = []
    for c in near:
        why = liquid(c, s)
        (reasons.setdefault(why, c) if why else good.append(c))
    if not good:
        return None, "no liquid contract near the money (" + "; ".join(list(reasons)[:2]) + ")"
    target = spot * (1.01 if right == "call" else 0.99)  # slightly out of the money: about 0.4-0.5 delta
    best = min(good, key=lambda c: abs(c["strike"] - target))
    return {**best, "spot": spot, "as_of": ch["quote_time"], "underlying": underlying}, ""


def implied_move(underlying: str, event: date, today: date, s: dict) -> dict | None:
    """The at-the-money straddle on the first expiry after the event, as a fraction of the stock price."""
    try:
        exp = pick_expiry(underlying, today, s, event + timedelta(days=1))
        if exp is None:
            return None
        ch = chain(underlying, exp)
    except Exception:
        return None
    spot = ch["spot"]
    puts = {p["strike"]: p for p in ch["puts"]}
    pairs = [(c, puts[c["strike"]]) for c in ch["calls"] if c["strike"] in puts and c.get("ask") and puts[c["strike"]].get("ask")]
    if not spot or not pairs:
        return None
    call, put = min(pairs, key=lambda cp: abs(cp[0]["strike"] - spot))
    return {"expiry": exp.isoformat(), "strike": call["strike"], "spot": spot, "call": {**call, "underlying": underlying, "as_of": ch["quote_time"]},
            "put": {**put, "underlying": underlying, "as_of": ch["quote_time"]}, "implied_move": (call["ask"] + put["ask"]) / spot}
