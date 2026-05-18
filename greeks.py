"""
Black-Scholes pricing, implied volatility, and delta.

We need delta to pick option strikes (Fyers' option-chain endpoint does NOT
return greeks directly).  The recipe is:

    1. Get the option's market mid-price (or LTP) from the chain.
    2. Solve Black-Scholes for the volatility that reproduces that price
       -> "implied volatility" (IV).
    3. Plug IV back into the BS delta formula.

Conventions
-----------
- All times are in YEARS (use trading-day fraction or calendar fraction --
  we use calendar 365 here, which is the standard market convention).
- Risk-free rate `r` is annualised continuously compounded.
- For Indian index options there are no dividends, so q = 0.
- option_type is "CE" (call) or "PE" (put).
"""

from __future__ import annotations

from math import erf, exp, log, sqrt


def _norm_cdf(x: float) -> float:
    """Standard-normal CDF using the math.erf primitive (no SciPy)."""
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def bs_price(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str,
) -> float:
    """Black-Scholes-Merton price for a European call/put."""
    option_type = option_type.upper()
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        # Degenerate cases -> intrinsic value.
        if option_type == "CE":
            return max(S - K, 0.0)
        return max(K - S, 0.0)

    sqrt_T = sqrt(T)
    d1 = (log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T

    if option_type == "CE":
        return S * _norm_cdf(d1) - K * exp(-r * T) * _norm_cdf(d2)
    return K * exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def bs_delta(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str,
) -> float:
    """Black-Scholes delta. Calls in [0, 1]; puts in [-1, 0]."""
    option_type = option_type.upper()
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        if option_type == "CE":
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0

    d1 = (log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * sqrt(T))
    if option_type == "CE":
        return _norm_cdf(d1)
    return _norm_cdf(d1) - 1.0


def implied_vol(
    price: float,
    S: float,
    K: float,
    T: float,
    r: float,
    option_type: str,
    tol: float = 1e-4,
    max_iter: int = 100,
) -> float:
    """
    Solve for IV using bisection. Returns NaN if no solution in [0.001, 5.0].

    Bisection is slower than Newton-Raphson but bullet-proof: monotonic in
    sigma, and we don't risk overshooting into negative territory.
    """
    if price is None or price <= 0 or T <= 0 or S <= 0 or K <= 0:
        return float("nan")

    # Reject obviously arbitraged prices.
    intrinsic_call = max(S - K * exp(-r * T), 0.0)
    intrinsic_put = max(K * exp(-r * T) - S, 0.0)
    if option_type.upper() == "CE" and price < intrinsic_call - 1e-6:
        return float("nan")
    if option_type.upper() == "PE" and price < intrinsic_put - 1e-6:
        return float("nan")

    lo, hi = 1e-3, 5.0
    plo = bs_price(S, K, T, r, lo, option_type) - price
    phi = bs_price(S, K, T, r, hi, option_type) - price
    if plo * phi > 0:
        return float("nan")  # no sign change -> no root in range

    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        pmid = bs_price(S, K, T, r, mid, option_type) - price
        if abs(pmid) < tol:
            return mid
        if plo * pmid < 0:
            hi, phi = mid, pmid
        else:
            lo, plo = mid, pmid
    return 0.5 * (lo + hi)


def delta_from_market_price(
    market_price: float,
    S: float,
    K: float,
    T: float,
    r: float,
    option_type: str,
) -> float:
    """One-shot helper: market price -> IV -> delta."""
    iv = implied_vol(market_price, S, K, T, r, option_type)
    if iv != iv:  # NaN
        return float("nan")
    return bs_delta(S, K, T, r, iv, option_type)
