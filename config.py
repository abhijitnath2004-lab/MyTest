"""
Configuration for the Fyers Supertrend options-spread bot.

Replace placeholder values with your own credentials, or set them as
environment variables (preferred for security).

How to obtain Fyers API credentials:
  1. Sign up / log in to https://myapi.fyers.in/
  2. Create a new app -> note down APP_ID (client_id) and SECRET_KEY.
  3. Set the redirect URI to something like
     https://trade.fyers.in/api-login/redirect-uri/index.html
"""

import os

from dotenv import load_dotenv

load_dotenv()

# ----------------------------- Fyers credentials ---------------------------- #
CLIENT_ID = os.getenv("FYERS_CLIENT_ID", "YOUR_APP_ID-100")
SECRET_KEY = os.getenv("FYERS_SECRET_KEY", "YOUR_SECRET_KEY")
REDIRECT_URI = os.getenv(
    "FYERS_REDIRECT_URI",
    "https://trade.fyers.in/api-login/redirect-uri/index.html",
)

FY_ID = os.getenv("FYERS_USER_ID", "YOUR_FYERS_ID")
TOTP_KEY = os.getenv("FYERS_TOTP_KEY", "YOUR_TOTP_SECRET")
PIN = os.getenv("FYERS_PIN", "YOUR_4_DIGIT_PIN")

ACCESS_TOKEN = os.getenv("FYERS_ACCESS_TOKEN", "")

# ----------------------------- Underlying / signal -------------------------- #
# Supertrend is computed on this underlying. Use an index for index options,
# or a stock symbol for stock options.
#   NSE:NIFTY50-INDEX        -> NIFTY weekly/monthly options
#   NSE:NIFTYBANK-INDEX      -> BANKNIFTY options
#   NSE:RELIANCE-EQ          -> Reliance stock options
UNDERLYING = os.getenv("UNDERLYING", "NSE:NIFTY50-INDEX")

# Resolution of the candles fed to Supertrend. Fyers accepts "60" for 1H.
RESOLUTION = os.getenv("RESOLUTION", "60")

# Days of history to pull when seeding the indicator.
LOOKBACK_DAYS = int(os.getenv("LOOKBACK_DAYS", "100"))

# Supertrend parameters.
ST_PERIOD = int(os.getenv("ST_PERIOD", "10"))
ST_MULTIPLIER = float(os.getenv("ST_MULTIPLIER", "3.0"))

# ----------------------------- Strategy params ------------------------------ #
# Number of lots per leg. Lot size is decided by the contract; we just multiply
# this by LOT_SIZE before sending the order.
NUM_LOTS = int(os.getenv("NUM_LOTS", "1"))
LOT_SIZE = int(os.getenv("LOT_SIZE", "75"))   # NIFTY=75, BANKNIFTY=30 (verify!)

# Delta targets for the two legs.
SHORT_DELTA = float(os.getenv("SHORT_DELTA", "0.40"))
LONG_DELTA = float(os.getenv("LONG_DELTA", "0.20"))

# At least this many TRADING SESSIONS (weekdays) until expiry when entering.
MIN_TRADING_SESSIONS = int(os.getenv("MIN_TRADING_SESSIONS", "6"))

# Risk-free rate used in the Black-Scholes delta calc. Indian 91-day T-bill is
# roughly 6.5-7% as of 2025; tweak via env if needed.
RISK_FREE_RATE = float(os.getenv("RISK_FREE_RATE", "0.07"))

# How many strikes above and below ATM to pull from the option chain.
STRIKE_COUNT = int(os.getenv("STRIKE_COUNT", "30"))

# ------------------------------ Order params -------------------------------- #
# NRML for carry-forward (most common for credit spreads), or INTRADAY/MARGIN.
PRODUCT_TYPE = os.getenv("PRODUCT_TYPE", "MARGIN")
ORDER_TYPE = int(os.getenv("ORDER_TYPE", "2"))   # 1=Limit, 2=Market, 3=SL-M, 4=SL-L
VALIDITY = os.getenv("VALIDITY", "DAY")

# Polling interval for the live loop.
POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))

# ------------------------------ Risk controls ------------------------------- #
DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"
LOG_FILE = os.getenv("LOG_FILE", "supertrend_bot.log")
STATE_FILE = os.getenv("STATE_FILE", "bot_state.json")
