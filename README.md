# JAVANA TRADER AI — Reverse Paper Scanner

**Mode: REVERSE_PAPER.** The scanner uses read-only public market data and sends informational Telegram alerts. It contains no exchange order-placement code.

## Signal logic

1. Read the Toobit USDT-M linear contract list and rank active contracts by 24-hour quote volume.
2. Use Toobit futures mark-price candles for OHLC and matching spot candles only for the volume series.
3. Exclude the currently forming candle.
4. A raw BUY requires EMA20 > EMA50 on 5m, 15m and 1h, RSI14 from 52 to 68, and completed 5m volume at least 1.15x the previous 20-candle average. Raw SELL uses mirrored conditions, RSI14 from 32 to 48.
5. Reverse the raw direction. Recalculate stop and targets using 1.5 × ATR(14) as risk, TP1 = 1.5R and TP2 = 2.5R. Original levels are never reused.
6. Deduplicate by contract, completed 5m candle and reversed direction. Sent signals are appended to data/state.json.

The reverse mapping is an experiment, not evidence that the opposite side has an edge. A reverse strategy can lose money too. Fees, slippage, funding, execution quality and gaps are not simulated in this first build. Do not trade it with real money.

## Setup

Add these repository Actions secrets (never commit or paste the bot token into source code):
- JAVANA_NEW_BOT_TOKEN: token for the new bot from BotFather (preferred).
- TELEGRAM_BOT_TOKEN: optional legacy fallback token.
- TELEGRAM_CHAT_ID: destination channel ID. The bot must be an administrator allowed to post.

Then open Actions → JAVANA Reverse Paper Scanner → Run workflow. Tests run before scanning. Missing token or chat ID secrets cause a clear failure. The scanner prefers JAVANA_NEW_BOT_TOKEN and falls back to TELEGRAM_BOT_TOKEN.

## Schedule and state

GitHub Actions cron runs approximately every five minutes; it is not realtime and GitHub may delay scheduled jobs. The workflow commits the paper signal log to data/state.json. It does not guarantee uninterrupted 24/7 service.

## Tests

python -m unittest discover -s tests -v

## Transparency

- No private exchange API key is used.
- No exchange order, leverage, position, or withdrawal endpoint is called.
- Alerts show original direction and reversed paper direction.
- The log records signal inputs and levels. Closed-trade win rate and profit factor are not yet calculated.
- This is software testing, not financial advice or a performance claim.
