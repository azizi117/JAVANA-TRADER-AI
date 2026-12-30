# JAVANA SMART TRADING

**Current mode: FORWARD_PAPER.** This project reads public Toobit USDT-M futures market data and publishes informational paper-analysis candidates to the static dashboard. It never places exchange orders.

## Direction and risk safeguards

- A bullish EMA20/EMA50 alignment on completed 5m, 15m and 1h candles, RSI14 in the 52–68 band, and 5m volume at least 1.15x its previous 20-candle average can produce a BUY candidate.
- The mirrored bearish alignment with RSI14 in the 32–48 band can produce a SELL candidate.
- There is no reverse-side mapping. BUY remains BUY and SELL remains SELL.
- Stop and targets are recalculated in the same direction using 1.5 × ATR(14) risk; TP1 = 1.5R and TP2 = 2.5R.
- The currently forming candle is excluded. Candidates are deduplicated by symbol, closed 5m candle and direction.
- Every candidate is labelled PAPER. No win-rate or profitability claim is made.

This is a simple rules-based research baseline, not a validated trading system or an AI model. It can lose money if used to make real decisions. Do not use it as a real-money signal service.

## Data coverage and refresh

- Crypto coverage: public Toobit USDT-M futures, ranked by 24h quote volume.
- The scheduled GitHub Actions job runs approximately every five minutes; GitHub may delay scheduled runs.
- The dashboard reads `data/analysis.json` and `data/signals.json` from GitHub Pages.
- Forex and XAUUSD are intentionally marked unavailable until a separate licensed/reliable price feed is configured. No synthetic price is displayed.
- Economic calendar/news, Telegram delivery, and true intraday chart rendering are not connected yet.

## Run and test

GitHub Actions → **JAVANA Forward Paper Analysis** → Run workflow.

```bash
python -m unittest discover -s tests -v
python engine.py
```

The legacy reverse scanner workflow is retired. `bot.py` exits immediately and cannot send reverse-direction alerts.

## Safety

- Public/read-only market endpoints only.
- No private exchange API keys, order-placement, leverage, position-management, or withdrawal endpoints.
- Paper candidates are not proof of an edge. Fees, funding, slippage, liquidity, and execution are not fully modelled.
