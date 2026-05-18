# Fyers Supertrend Bot (1H)

A small Python bot that trades a single symbol on the Fyers v3 API based on
the **Supertrend** indicator computed on **1-hour candles**.

## Files

| File | Purpose |
|------|---------|
| `config.py` | All credentials and trading parameters (reads from `.env`). |
| `supertrend.py` | Pure-Python Supertrend indicator (ATR + trailing bands). |
| `fyers_auth.py` | Helper to obtain a Fyers v3 access token via the auth-code flow. |
| `supertrend_bot.py` | The main bot loop: fetch candles, compute signal, place orders. |
| `requirements.txt` | Python dependencies. |
| `.env.example` | Template for environment variables. |

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# edit .env with your Fyers app id, secret key, etc.
```

## Get an access token

```bash
python fyers_auth.py
```

1. It prints a login URL. Open it in a browser and log in.
2. Fyers redirects you to your redirect URI with `?auth_code=...` in the URL.
3. Paste the `auth_code` into the prompt.
4. The script prints the access token. Put it into `.env` as
   `FYERS_ACCESS_TOKEN=...`.

> Access tokens are valid roughly until the next trading day. You will need
> to regenerate it daily.

## Run the bot

```bash
# Paper-trade first (no real orders are placed):
DRY_RUN=true python supertrend_bot.py

# Once you are confident, switch to live:
DRY_RUN=false python supertrend_bot.py
```

## Strategy summary

- Resolution: `60` (1-hour candles).
- Indicator: Supertrend with `period = 10`, `multiplier = 3.0` (configurable).
- Signal: act on the **most recently closed** candle, never the in-progress one.
  - Flip from down-trend to up-trend -> close any short, open long.
  - Flip from up-trend to down-trend -> close any long, open short.
- Order type: market (`type=2`), product type: `INTRADAY` by default.

## Important caveats

- This is a reference implementation, not financial advice. Test thoroughly
  on `DRY_RUN=true` and with small quantities before scaling up.
- Short-selling cash equity intraday is allowed (`INTRADAY`), but **not**
  with `CNC`. Adjust `PRODUCT_TYPE` to match what you intend to trade.
- The bot does not implement stop-loss, position sizing, or slippage models.
  Add those before going live with meaningful capital.
- Make sure the system clock is correct; the Fyers history API depends on it.
