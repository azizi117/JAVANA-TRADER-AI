# JAVANA TRADER AI

An independent, local-first trading research and execution prototype for MetaTrader 5. This repository is separate from the JAVANA social website.

## Current stage

**Prototype / paper mode.** The bot reads market candles from a locally running MT5 terminal, calculates EMA, RSI, MACD and ATR, then logs qualified signals. It does not place orders by default.

## Safety defaults

- `enable_demo_orders` is `false` in the example configuration.
- If demo execution is explicitly enabled, the program refuses to send orders unless MT5 reports an account in DEMO mode (`trade_mode == 0`).
- There is no real-account execution mode.
- Never commit broker passwords, tokens, account credentials, or personal data.
- Risk limits are safeguards, not guarantees against gaps, slippage, rejected orders, outages, or broker errors.

## Requirements

- Windows desktop or Windows VPS with MetaTrader 5 installed and logged into a demo account.
- Python 3.10+ (64-bit recommended).
- Dependencies listed in `requirements.txt`.

## Setup

1. Copy `config.example.json` to `config.json`.
2. Adjust symbols to the exact names shown in the broker's MT5 Market Watch.
3. Install dependencies: `python -m pip install -r requirements.txt`.
4. Open MT5 and sign in to a demo account.
5. Run: `python bot.py --config config.json`.

Keep `enable_demo_orders` set to `false` for initial testing. The first milestone is verifying data access and reviewing paper signals.

## Prototype strategy

- Trend: EMA 20 / EMA 50 crossover.
- Momentum filters: RSI and MACD histogram.
- Stop distance: 1.5 × ATR(14); target distance: 2 × stop distance.
- Position sizing uses MT5's profit calculator and a configured risk percentage.
- Filters include maximum spread, one bot position per symbol, maximum open positions, and an equity-loss stop for the running session.

The strategy evaluates completed candles only. It is experimental and makes no profit promise.

## Limitations / roadmap

This is currently a command-line prototype, not a finished hosted service or GUI. Historical backtesting, walk-forward validation, news filters, portfolio correlation checks, persistent daily risk accounting, robust broker-specific filling-mode selection, monitoring, and a web dashboard remain future work.

Forex and crypto symbols are available only when the connected MT5 broker offers them. Crypto may be offered as CFDs and is not the same as holding spot cryptocurrency.

## Project independence

This repository is the standalone home of JAVANA TRADER AI. It is not part of, and does not deploy to, the JAVANA website.
