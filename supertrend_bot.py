"""
Fyers Supertrend trading bot (1-hour chart).

Logic
-----
- Every POLL_INTERVAL_SECONDS the bot:
    1. Fetches recent 1-hour candles for SYMBOL via the Fyers History API.
    2. Computes the Supertrend indicator on those candles.
    3. Detects a flip on the most recently CLOSED candle (we ignore the
       in-progress candle to avoid acting on noise).
    4. If a flip from down -> up occurs while flat or short  -> BUY.
       If a flip from up -> down occurs while flat or long   -> SELL.

Position tracking is in-memory only; on restart the bot re-reads the broker
positions to seed its state.

Run with DRY_RUN=true (default) to validate without placing real orders.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd

import config
from fyers_auth import get_fyers_client
from supertrend import supertrend

# --------------------------------- logging ---------------------------------- #
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.FileHandler(config.LOG_FILE), logging.StreamHandler()],
)
log = logging.getLogger("supertrend-bot")


# ---------------------------- Fyers API helpers ----------------------------- #
def fetch_history(fyers, symbol: str, resolution: str, days: int) -> pd.DataFrame:
    """Fetch historical candles and return as a DataFrame."""
    end_date = datetime.now().date()
    start_date = end_date - timedelta(days=days)

    payload = {
        "symbol": symbol,
        "resolution": resolution,
        "date_format": "1",
        "range_from": start_date.strftime("%Y-%m-%d"),
        "range_to": end_date.strftime("%Y-%m-%d"),
        "cont_flag": "1",
    }
    resp = fyers.history(data=payload)
    if resp.get("s") != "ok":
        raise RuntimeError(f"history() failed: {resp}")

    rows = resp.get("candles", [])
    df = pd.DataFrame(
        rows, columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.tz_convert(
        "Asia/Kolkata"
    )
    df = df.set_index("datetime").sort_index()
    return df


def get_open_position(fyers, symbol: str) -> int:
    """Return net quantity for `symbol` from the broker. Negative = short."""
    resp = fyers.positions()
    if resp.get("s") != "ok":
        log.warning("positions() failed: %s", resp)
        return 0
    for p in resp.get("netPositions", []):
        if p.get("symbol") == symbol:
            return int(p.get("netQty", 0))
    return 0


def place_order(fyers, symbol: str, side: int, qty: int) -> dict:
    """
    Place a market order. side=1 -> BUY, side=-1 -> SELL.
    Honors config.DRY_RUN.
    """
    payload = {
        "symbol": symbol,
        "qty": qty,
        "type": config.ORDER_TYPE,        # 2 = Market
        "side": side,                     # 1 = Buy, -1 = Sell
        "productType": config.PRODUCT_TYPE,
        "limitPrice": 0,
        "stopPrice": 0,
        "validity": config.VALIDITY,
        "disclosedQty": 0,
        "offlineOrder": False,
    }
    side_str = "BUY" if side == 1 else "SELL"
    if config.DRY_RUN:
        log.info("[DRY_RUN] Would place %s %s qty=%d", side_str, symbol, qty)
        return {"s": "ok", "dry_run": True}

    resp = fyers.place_order(data=payload)
    log.info("Order response (%s %s qty=%d): %s", side_str, symbol, qty, resp)
    return resp


# --------------------------------- bot core --------------------------------- #
class SupertrendBot:
    def __init__(self, fyers):
        self.fyers = fyers
        self.position: int = 0   # +qty long, -qty short, 0 flat
        self.last_signal_time: Optional[pd.Timestamp] = None

    def sync_position(self) -> None:
        if config.DRY_RUN:
            return
        self.position = get_open_position(self.fyers, config.SYMBOL)
        log.info("Synced position from broker: %d", self.position)

    def step(self) -> None:
        df = fetch_history(
            self.fyers,
            config.SYMBOL,
            config.RESOLUTION,
            config.LOOKBACK_DAYS,
        )
        if len(df) < config.ST_PERIOD + 5:
            log.warning("Not enough candles: %d", len(df))
            return

        st_df = supertrend(df, period=config.ST_PERIOD, multiplier=config.ST_MULTIPLIER)

        # Use the last CLOSED candle (drop the in-progress one).
        closed = st_df.iloc[:-1]
        if len(closed) < 2:
            return

        last = closed.iloc[-1]
        prev = closed.iloc[-2]

        candle_time = closed.index[-1]
        log.info(
            "Candle %s | close=%.2f | st=%.2f | trend=%s",
            candle_time,
            last["close"],
            last["supertrend"],
            "UP" if last["in_uptrend"] else "DOWN",
        )

        # Avoid acting twice on the same candle.
        if self.last_signal_time == candle_time:
            return

        flip_to_up = (not prev["in_uptrend"]) and last["in_uptrend"]
        flip_to_down = prev["in_uptrend"] and (not last["in_uptrend"])

        if flip_to_up:
            log.info("Supertrend flipped UP -> BUY signal")
            self._go_long()
            self.last_signal_time = candle_time
        elif flip_to_down:
            log.info("Supertrend flipped DOWN -> SELL signal")
            self._go_short()
            self.last_signal_time = candle_time

    def _go_long(self) -> None:
        # Close any short, then open long.
        if self.position < 0:
            place_order(self.fyers, config.SYMBOL, side=1, qty=abs(self.position))
            self.position = 0
        if self.position == 0:
            place_order(self.fyers, config.SYMBOL, side=1, qty=config.QUANTITY)
            self.position = config.QUANTITY

    def _go_short(self) -> None:
        # Close any long, then open short (only if product type allows).
        if self.position > 0:
            place_order(self.fyers, config.SYMBOL, side=-1, qty=self.position)
            self.position = 0
        if self.position == 0:
            place_order(self.fyers, config.SYMBOL, side=-1, qty=config.QUANTITY)
            self.position = -config.QUANTITY

    def run(self) -> None:
        log.info(
            "Starting bot | symbol=%s qty=%d period=%d mult=%.1f dry_run=%s",
            config.SYMBOL,
            config.QUANTITY,
            config.ST_PERIOD,
            config.ST_MULTIPLIER,
            config.DRY_RUN,
        )
        self.sync_position()
        while True:
            try:
                self.step()
            except Exception as exc:  # noqa: BLE001
                log.exception("Error in bot loop: %s", exc)
            time.sleep(config.POLL_INTERVAL_SECONDS)


# ----------------------------------- main ----------------------------------- #
def main() -> None:
    if not config.ACCESS_TOKEN:
        raise SystemExit(
            "FYERS_ACCESS_TOKEN is not set. Run `python fyers_auth.py` first."
        )
    fyers = get_fyers_client(config.ACCESS_TOKEN)

    # Sanity-check the token.
    profile = fyers.get_profile()
    if profile.get("s") != "ok":
        raise SystemExit(f"Invalid access token: {profile}")
    log.info("Logged in as %s", profile["data"].get("name"))

    bot = SupertrendBot(fyers)
    bot.run()


if __name__ == "__main__":
    main()
