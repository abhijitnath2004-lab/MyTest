# Fyers Supertrend Options Bot (1H)

A Python bot that trades **vertical credit spreads** on Fyers v3 based on a
**Supertrend(10, 3)** signal computed on **1-hour candles** of an underlying
(e.g. NIFTY50, BANKNIFTY).

## Strategy

| Supertrend flip | Action |
|-----------------|--------|
| Red -> **Green** (bullish) | **Bull put spread**: SELL PE near 0.40 \|delta\|, BUY PE near 0.20 \|delta\| |
| Green -> **Red** (bearish) | **Bear call spread**: SELL CE near 0.40 \|delta\|, BUY CE near 0.20 \|delta\| |
| Opposite flip | Square off both legs of the active spread, then open the new spread |

- Both legs use the **same expiry**, chosen as the soonest one with at least
  **6 trading sessions** remaining (configurable).
- Deltas are computed locally using Black-Scholes + bisection IV (Fyers'
  option-chain endpoint does not return greeks).

## Files

| File | Purpose |
|------|---------|
| `config.py` / `.env.example` | All credentials and strategy parameters |
| `supertrend.py` | Supertrend indicator (ATR + trailing bands) |
| `greeks.py` | Black-Scholes price/IV/delta (no SciPy needed) |
| `option_chain.py` | Expiry picker + delta-based strike selection |
| `fyers_auth.py` | Fyers v3 access-token helper |
| `supertrend_bot.py` | Main loop: fetch candles, detect flips, trade spreads |
| `requirements.txt` | Python dependencies |

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env       # fill in client_id, secret, etc.
python fyers_auth.py       # paste auth_code, copy access token to .env
```

Important env vars:

```bash
UNDERLYING=NSE:NIFTY50-INDEX
NUM_LOTS=1
LOT_SIZE=75                # verify for the contract you trade
SHORT_DELTA=0.40
LONG_DELTA=0.20
MIN_TRADING_SESSIONS=6
DRY_RUN=true
```

## Run

```bash
DRY_RUN=true  python supertrend_bot.py    # paper-trade
DRY_RUN=false python supertrend_bot.py    # live
```

State is persisted to `bot_state.json` so the bot remembers open legs across
restarts.

## Caveats

- **Lot size**: NIFTY/BANKNIFTY contract sizes change. Confirm `LOT_SIZE` for
  your current contract before going live.
- **Trading-session counting**: weekday-based; does NOT subtract NSE holidays.
  For exact accounting, plug in the official holiday list inside
  `option_chain.trading_sessions_between`.
- **Delta accuracy**: derived from the chain's mid/LTP; illiquid strikes can
  yield distorted IVs. The bot already filters NaN deltas.
- **Margin**: bull-put / bear-call spreads should run under `MARGIN`/`NRML`
  product. The bot buys the hedge **first** and squares off the short leg
  **first** so you are never naked-short for more than one tick.
- **Stop loss**: there is no price-based stop. The "stop loss" is the
  Supertrend flip itself, exactly as specified.
- This is a reference implementation, not financial advice. Test thoroughly
  on `DRY_RUN=true` before risking capital.
