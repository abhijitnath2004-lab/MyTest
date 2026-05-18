"""
Supertrend indicator implementation.

The Supertrend is built on top of the Average True Range (ATR):

    HL2          = (high + low) / 2
    upper_basic  = HL2 + multiplier * ATR
    lower_basic  = HL2 - multiplier * ATR

Final upper / lower bands trail the price, and the Supertrend line flips
direction when price closes through the active band.

The function returns the dataframe enriched with:
  - atr           : the ATR series
  - upperband     : final upper band (after trailing logic)
  - lowerband     : final lower band (after trailing logic)
  - supertrend    : the Supertrend line value
  - in_uptrend    : True when trend is up (line is below price), False otherwise
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _atr(df: pd.DataFrame, period: int) -> pd.Series:
    """Wilder's Average True Range."""
    high = df["high"]
    low = df["low"]
    prev_close = df["close"].shift(1)

    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    # Wilder's smoothing == ewm with alpha = 1/period
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def supertrend(
    df: pd.DataFrame,
    period: int = 10,
    multiplier: float = 3.0,
) -> pd.DataFrame:
    """
    Compute the Supertrend indicator.

    Parameters
    ----------
    df : pd.DataFrame
        Must contain columns: high, low, close.
    period : int
        ATR length (default 10).
    multiplier : float
        ATR multiplier (default 3.0).
    """
    if not {"high", "low", "close"}.issubset(df.columns):
        raise ValueError("DataFrame must contain 'high', 'low', 'close' columns")

    out = df.copy()
    atr = _atr(out, period)
    hl2 = (out["high"] + out["low"]) / 2.0

    upper_basic = hl2 + multiplier * atr
    lower_basic = hl2 - multiplier * atr

    final_upper = upper_basic.copy()
    final_lower = lower_basic.copy()

    n = len(out)
    close = out["close"].values
    ub = upper_basic.values
    lb = lower_basic.values
    fu = final_upper.values.copy()
    fl = final_lower.values.copy()

    # Trail the bands so they only widen when the trend favors them.
    for i in range(1, n):
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or close[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or close[i - 1] < fl[i - 1]) else fl[i - 1]

    # Determine trend direction.
    st = np.full(n, np.nan)
    in_up = np.zeros(n, dtype=bool)

    # Seed the first valid row.
    if n > 0:
        st[0] = fu[0]
        in_up[0] = close[0] > fu[0]

    for i in range(1, n):
        prev_st = st[i - 1]
        if prev_st == fu[i - 1]:
            # Previously in downtrend (line on top).
            if close[i] > fu[i]:
                st[i] = fl[i]
                in_up[i] = True
            else:
                st[i] = fu[i]
                in_up[i] = False
        else:
            # Previously in uptrend (line below price).
            if close[i] < fl[i]:
                st[i] = fu[i]
                in_up[i] = False
            else:
                st[i] = fl[i]
                in_up[i] = True

    out["atr"] = atr
    out["upperband"] = fu
    out["lowerband"] = fl
    out["supertrend"] = st
    out["in_uptrend"] = in_up
    return out
