"""
Fyers Supertrend OPTIONS bot (1-hour chart).

Strategy
--------
Bullish flip (Supertrend turns GREEN on the underlying):
    * SELL  PE near 0.40 |delta|
    * BUY   PE near 0.20 |delta|     (further OTM hedge)
    -> a BULL PUT credit spread.

Bearish flip (Supertrend turns RED):
    * SELL  CE near 0.40 |delta|
    * BUY   CE near 0.20 |delta|     (further OTM hedge)
    -> a BEAR CALL credit spread.

Stop loss:
    On the OPPOSITE flip, square off both legs of the active spread. Then
    open the new spread per the new trend.

Expiry:
    Choose the soonest expiry that is at least MIN_TRADING_SESSIONS (default 6)
    weekdays away. Holiday-aware accounting is left as an exercise; see
    option_chain.trading_sessions_between for the assumption.

Position state is persisted to STATE_FILE so a restart preserves open legs.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

import pandas as pd

import config
from fyers_auth import get_fyers_client
from option_chain import (
    OptionLeg,
    fetch_option_chain,
    fetch_spot,
    list_expiries,
    pick_expiry,
    select_credit_spread,
)
from supertrend import supertrend

# --------------------------------- logging ---------------------------------- #
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.FileHandler(config.LOG_FILE), logging.StreamHandler()],
)
log = logging.getLogger("supertrend-bot")


# ------------------------------- state model ------------------------------- #
@dataclass
class OpenLeg:
    symbol: str
    side: int          # 1 = bought, -1 = sold (held)
    qty: int           # absolute, in contracts


@dataclass
class BotState:
    spread_type: Optional[str] = None    # "BULL_PUT", "BEAR_CALL", or None
    legs: List[OpenLeg] = field(default_factory=list)
    last_signal_time: Optional[str] = None  # ISO timestamp of the last acted candle


def save_state(state: BotState) -> None:
    with open(config.STATE_FILE, "w") as f:
        json.dump(
            {
                "spread_type": state.spread_type,
                "legs": [asdict(l) for l in state.legs],
                "last_signal_time": state.last_signal_time,
            },
            f,
            indent=2,
        )


def load_state() -> BotState:
    if not os.path.exists(config.STATE_FILE):
        return BotState()
    try:
        with open(config.STATE_FILE) as f:
            d = json.load(f)
        return BotState(
            spread_type=d.get("spread_type"),
            legs=[OpenLeg(**l) for l in d.get("legs", [])],
            last_signal_time=d.get("last_signal_time"),
        )
    except Exception as exc:                                # noqa: BLE001
        log.warning("Could not load state file (%s); starting fresh.", exc)
        return BotState()


# ----------------------------- Fyers helpers -------------------------------- #
def fetch_history(fyers, symbol: str, resolution: str, days: int) -> pd.DataFrame:
    """Fetch historical candles for the underlying."""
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
    return df.set_index("datetime").sort_index()


def place_order(fyers, symbol: str, side: int, qty: int, tag: str = "") -> dict:
    """Market order. side: 1=BUY, -1=SELL. Honors DRY_RUN."""
    payload = {
        "symbol": symbol,
        "qty": qty,
        "type": config.ORDER_TYPE,
        "side": side,
        "productType": config.PRODUCT_TYPE,
        "limitPrice": 0,
        "stopPrice": 0,
        "validity": config.VALIDITY,
        "disclosedQty": 0,
        "offlineOrder": False,
    }
    side_str = "BUY" if side == 1 else "SELL"
    if config.DRY_RUN:
        log.info("[DRY_RUN] %s %s %s qty=%d", tag, side_str, symbol, qty)
        return {"s": "ok", "dry_run": True}

    resp = fyers.place_order(data=payload)
    log.info("[ORDER] %s %s %s qty=%d -> %s", tag, side_str, symbol, qty, resp)
    if resp.get("s") != "ok":
        raise RuntimeError(f"place_order failed for {symbol}: {resp}")
    return resp


# ---------------------------------- bot ------------------------------------- #
class SupertrendOptionsBot:
    def __init__(self, fyers):
        self.fyers = fyers
        self.state = load_state()

    # --- entry / exit ------------------------------------------------------- #
    def _enter_spread(self, side: str) -> None:
        """side = 'PUT' for bull-put, 'CALL' for bear-call."""
        spot = fetch_spot(self.fyers, config.UNDERLYING)
        chain_root = fetch_option_chain(
            self.fyers, config.UNDERLYING, strike_count=config.STRIKE_COUNT
        )
        expiries = list_expiries(chain_root)
        expiry = pick_expiry(expiries, config.MIN_TRADING_SESSIONS)
        log.info(
            "Spot=%.2f | chosen expiry=%s (%d sessions away)",
            spot, expiry.date, expiry.sessions_away,
        )

        # Re-fetch the chain explicitly for the chosen expiry so we have
        # accurate strikes/prices for that expiry only.
        chain_for_expiry = fetch_option_chain(
            self.fyers,
            config.UNDERLYING,
            strike_count=config.STRIKE_COUNT,
            expiry_epoch=expiry.epoch,
        )

        short_leg, long_leg = select_credit_spread(
            chain_for_expiry,
            spot=spot,
            expiry=expiry,
            side=side,
            short_target_delta=config.SHORT_DELTA,
            long_target_delta=config.LONG_DELTA,
            risk_free_rate=config.RISK_FREE_RATE,
        )

        qty = config.NUM_LOTS * config.LOT_SIZE

        # Buy the hedge FIRST (margin benefit kicks in only when the long leg
        # is already in your account when the short leg is sent).
        place_order(self.fyers, long_leg.symbol, side=1, qty=qty, tag="HEDGE-BUY")
        place_order(self.fyers, short_leg.symbol, side=-1, qty=qty, tag="SHORT-SELL")

        self.state.spread_type = "BULL_PUT" if side == "PUT" else "BEAR_CALL"
        self.state.legs = [
            OpenLeg(symbol=long_leg.symbol, side=1, qty=qty),
            OpenLeg(symbol=short_leg.symbol, side=-1, qty=qty),
        ]
        save_state(self.state)
        log.info("Spread opened: %s", self.state.spread_type)

    def _exit_spread(self, reason: str) -> None:
        if not self.state.legs:
            return
        log.info("Exiting %s spread (%s)", self.state.spread_type, reason)

        # Close short legs FIRST (buy them back), then sell the hedge. This
        # avoids the moment when you hold an unhedged naked long short.
        legs_sorted = sorted(self.state.legs, key=lambda l: l.side)  # side=-1 first
        for leg in legs_sorted:
            opposite = 1 if leg.side == -1 else -1
            place_order(
                self.fyers, leg.symbol, side=opposite, qty=leg.qty, tag="EXIT"
            )

        self.state.spread_type = None
        self.state.legs = []
        save_state(self.state)

    # --- main loop ---------------------------------------------------------- #
    def step(self) -> None:
        df = fetch_history(
            self.fyers, config.UNDERLYING, config.RESOLUTION, config.LOOKBACK_DAYS
        )
        if len(df) < config.ST_PERIOD + 5:
            log.warning("Not enough candles: %d", len(df))
            return

        st_df = supertrend(df, period=config.ST_PERIOD, multiplier=config.ST_MULTIPLIER)

        # Use only CLOSED candles (drop the in-progress bar).
        closed = st_df.iloc[:-1]
        if len(closed) < 2:
            return

        last = closed.iloc[-1]
        prev = closed.iloc[-2]
        candle_time = closed.index[-1]
        candle_iso = candle_time.isoformat()

        log.info(
            "%s | close=%.2f st=%.2f trend=%s | spread=%s",
            candle_time,
            last["close"],
            last["supertrend"],
            "GREEN" if last["in_uptrend"] else "RED",
            self.state.spread_type or "FLAT",
        )

        if self.state.last_signal_time == candle_iso:
            return  # already acted on this candle

        flip_to_green = (not prev["in_uptrend"]) and last["in_uptrend"]
        flip_to_red = prev["in_uptrend"] and (not last["in_uptrend"])

        if flip_to_green:
            log.info("Supertrend flipped GREEN -> open BULL PUT spread")
            if self.state.spread_type == "BEAR_CALL":
                self._exit_spread("supertrend flipped GREEN")
            if self.state.spread_type is None:
                self._enter_spread("PUT")
            self.state.last_signal_time = candle_iso
            save_state(self.state)

        elif flip_to_red:
            log.info("Supertrend flipped RED -> open BEAR CALL spread")
            if self.state.spread_type == "BULL_PUT":
                self._exit_spread("supertrend flipped RED")
            if self.state.spread_type is None:
                self._enter_spread("CALL")
            self.state.last_signal_time = candle_iso
            save_state(self.state)

    def run(self) -> None:
        log.info(
            "Bot starting | underlying=%s lots=%d lot_size=%d "
            "short_delta=%.2f long_delta=%.2f min_sessions=%d dry_run=%s",
            config.UNDERLYING,
            config.NUM_LOTS,
            config.LOT_SIZE,
            config.SHORT_DELTA,
            config.LONG_DELTA,
            config.MIN_TRADING_SESSIONS,
            config.DRY_RUN,
        )
        if self.state.spread_type:
            log.info(
                "Resuming with open %s spread: %s",
                self.state.spread_type,
                [l.symbol for l in self.state.legs],
            )

        while True:
            try:
                self.step()
            except Exception as exc:                       # noqa: BLE001
                log.exception("Loop error: %s", exc)
            time.sleep(config.POLL_INTERVAL_SECONDS)


# ---------------------------------- main ------------------------------------ #
def main() -> None:
    if not config.ACCESS_TOKEN:
        raise SystemExit(
            "FYERS_ACCESS_TOKEN is not set. Run `python fyers_auth.py` first."
        )
    fyers = get_fyers_client(config.ACCESS_TOKEN)
    profile = fyers.get_profile()
    if profile.get("s") != "ok":
        raise SystemExit(f"Invalid access token: {profile}")
    log.info("Logged in as %s", profile["data"].get("name"))

    SupertrendOptionsBot(fyers).run()


if __name__ == "__main__":
    main()
