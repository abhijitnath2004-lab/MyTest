"""
Helpers for picking the right expiry and strikes from the Fyers option chain.

Why this module exists
----------------------
- Fyers' `optionchain` endpoint returns strikes with LTP/bid/ask but NOT
  greeks. We compute delta locally (see greeks.py).
- The strategy needs:
    * an expiry at least N trading sessions away (default 6)
    * a "short" leg whose |delta| is closest to 0.4
    * a "long"  leg whose |delta| is closest to 0.2 (further OTM hedge)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import List, Optional

from greeks import delta_from_market_price

log = logging.getLogger("option-chain")


# --------------------------------- types ------------------------------------ #
@dataclass
class OptionLeg:
    symbol: str            # e.g. "NSE:NIFTY25JAN23000PE"
    strike: float
    option_type: str       # "CE" or "PE"
    ltp: float
    delta: float           # signed: calls in [0,1], puts in [-1,0]
    expiry_epoch: int


@dataclass
class Expiry:
    epoch: int             # seconds since epoch
    date: date             # expiry calendar date
    sessions_away: int     # weekday count between today (excl) and expiry (incl)


# ------------------------------ trading days -------------------------------- #
def trading_sessions_between(today: date, expiry_day: date) -> int:
    """
    Count weekdays (Mon-Fri) between today (exclusive) and expiry (inclusive).

    NOTE: This does NOT subtract NSE holidays. It is an upper bound; if you
    need exactness, plug in the official holiday calendar from
    https://www.nseindia.com/resources/exchange-communication-holidays.
    """
    if expiry_day <= today:
        return 0
    n = 0
    cur = today + timedelta(days=1)
    while cur <= expiry_day:
        if cur.weekday() < 5:  # 0=Mon, 4=Fri
            n += 1
        cur += timedelta(days=1)
    return n


def parse_expiry_date(epoch: int) -> date:
    """Fyers gives expiry as a unix epoch (UTC). Return its IST calendar date."""
    return (
        datetime.utcfromtimestamp(epoch) + timedelta(hours=5, minutes=30)
    ).date()


# --------------------------- option-chain fetch ----------------------------- #
def fetch_option_chain(fyers, underlying: str, strike_count: int = 50, expiry_epoch: Optional[int] = None) -> dict:
    """
    Wrapper around fyers.optionchain that surfaces clean errors.

    `underlying` should be in Fyers format, e.g. NSE:NIFTY50-INDEX.
    `strike_count` is the number of strikes returned ABOVE and BELOW ATM.
    """
    payload = {
        "symbol": underlying,
        "strikecount": strike_count,
        "timestamp": str(expiry_epoch) if expiry_epoch else "",
    }
    resp = fyers.optionchain(data=payload)
    if resp.get("s") != "ok":
        raise RuntimeError(f"optionchain() failed: {resp}")
    return resp["data"]


def list_expiries(chain_data: dict) -> List[Expiry]:
    """Return all expiries advertised by the chain endpoint, soonest first."""
    today = date.today()
    out = []
    for e in chain_data.get("expiryData", []):
        epoch = int(e["expiry"])
        d = parse_expiry_date(epoch)
        out.append(
            Expiry(
                epoch=epoch,
                date=d,
                sessions_away=trading_sessions_between(today, d),
            )
        )
    out.sort(key=lambda x: x.epoch)
    return out


def pick_expiry(expiries: List[Expiry], min_sessions: int) -> Expiry:
    """Pick the soonest expiry that is at least `min_sessions` away."""
    candidates = [e for e in expiries if e.sessions_away >= min_sessions]
    if not candidates:
        raise RuntimeError(
            f"No expiry has >= {min_sessions} trading sessions left. "
            f"Available: {[(str(e.date), e.sessions_away) for e in expiries]}"
        )
    return candidates[0]


# ----------------------------- strike picking ------------------------------- #
def _build_legs(
    chain_data: dict,
    spot: float,
    expiry: Expiry,
    risk_free_rate: float,
) -> List[OptionLeg]:
    """Convert the raw chain rows into OptionLeg objects with deltas attached."""
    today_dt = datetime.now()
    expiry_dt = datetime.combine(expiry.date, datetime.min.time()).replace(
        hour=15, minute=30  # NSE close
    )
    T_years = max((expiry_dt - today_dt).total_seconds(), 0) / (365.0 * 86400.0)

    legs: List[OptionLeg] = []
    for row in chain_data.get("optionsChain", []):
        opt_type = row.get("option_type", "").upper()
        if opt_type not in ("CE", "PE"):
            continue
        strike = float(row.get("strike_price", 0) or 0)
        if strike <= 0:
            continue

        # Prefer mid of bid/ask, fall back to LTP.
        bid = float(row.get("bid", 0) or 0)
        ask = float(row.get("ask", 0) or 0)
        ltp = float(row.get("ltp", 0) or 0)
        price = (bid + ask) / 2 if bid > 0 and ask > 0 else ltp
        if price <= 0:
            continue

        delta = delta_from_market_price(
            price, spot, strike, T_years, risk_free_rate, opt_type
        )
        if delta != delta:  # NaN -> skip
            continue

        legs.append(
            OptionLeg(
                symbol=row.get("symbol", ""),
                strike=strike,
                option_type=opt_type,
                ltp=ltp if ltp > 0 else price,
                delta=delta,
                expiry_epoch=expiry.epoch,
            )
        )
    return legs


def select_credit_spread(
    chain_data: dict,
    spot: float,
    expiry: Expiry,
    side: str,                     # "PUT" (bull put spread) or "CALL" (bear call spread)
    short_target_delta: float = 0.40,
    long_target_delta: float = 0.20,
    risk_free_rate: float = 0.07,
) -> tuple[OptionLeg, OptionLeg]:
    """
    Pick the (short_leg, long_leg) pair for the requested credit spread.

    For a bull-put spread (side="PUT"): both legs are PEs. Short has higher
    |delta| (~0.4), long has lower |delta| (~0.2) and a strictly LOWER strike.

    For a bear-call spread (side="CALL"): both legs are CEs. Short has higher
    |delta| (~0.4), long has lower |delta| (~0.2) and a strictly HIGHER strike.
    """
    side = side.upper()
    target_type = "PE" if side == "PUT" else "CE"

    legs = [
        l for l in _build_legs(chain_data, spot, expiry, risk_free_rate)
        if l.option_type == target_type
    ]
    if not legs:
        raise RuntimeError(f"No {target_type} legs with valid deltas found.")

    # Pick short leg: |delta| closest to short_target_delta.
    short_leg = min(legs, key=lambda l: abs(abs(l.delta) - short_target_delta))

    # Pick long leg: |delta| closest to long_target_delta AND further OTM
    # than the short. "Further OTM" means strictly lower strike for puts,
    # strictly higher strike for calls.
    if side == "PUT":
        otm_legs = [l for l in legs if l.strike < short_leg.strike]
    else:
        otm_legs = [l for l in legs if l.strike > short_leg.strike]

    if not otm_legs:
        raise RuntimeError(
            f"No {target_type} strikes further OTM than {short_leg.symbol} "
            f"to act as a hedge."
        )
    long_leg = min(otm_legs, key=lambda l: abs(abs(l.delta) - long_target_delta))

    log.info(
        "%s spread chosen | SHORT %s strike=%.0f delta=%.3f ltp=%.2f | "
        "LONG %s strike=%.0f delta=%.3f ltp=%.2f",
        side,
        short_leg.symbol, short_leg.strike, short_leg.delta, short_leg.ltp,
        long_leg.symbol,  long_leg.strike,  long_leg.delta,  long_leg.ltp,
    )
    return short_leg, long_leg


# --------------------------- spot price helper ------------------------------ #
def fetch_spot(fyers, underlying: str) -> float:
    """Get current LTP of the underlying via the Quotes API."""
    resp = fyers.quotes(data={"symbols": underlying})
    if resp.get("s") != "ok":
        raise RuntimeError(f"quotes() failed for {underlying}: {resp}")
    rows = resp.get("d", [])
    if not rows:
        raise RuntimeError(f"No quote returned for {underlying}")
    return float(rows[0]["v"]["lp"])
