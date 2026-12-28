# JAVANA TRADER AI

An independent, local-first AI-assisted trading research prototype for MetaTrader 5. This repository is separate from the JAVANA social website.

## AI architecture in this prototype

- **Feature engineering:** returns, candle range/body, EMA spread, RSI, MACD momentum, ATR-normalized volatility, and tick-volume change.
- **Machine learning:** a separate gradient-boosting classifier for each symbol/timeframe. It estimates BUY / SELL / NEUTRAL classes from historical candles.
- **Confidence gate:** predictions below the configured confidence threshold are rejected.
- **Technical confirmation:** by default, AI direction must agree with EMA trend and MACD momentum.
- **Risk engine:** ATR-based stop/target, broker-aware position sizing, spread ceiling, position limits, and a session equity-loss stop.
- **Execution guard:** order execution is disabled by default; if explicitly enabled, only an MT5 DEMO account is accepted.

This is a trainable baseline ML system, not a human-level general intelligence or a guaranteed profitable strategy. An optional GPT market reviewer now checks each non-neutral technical signal through the OpenAI Responses API. GPT is advisory-only: it can approve or veto the proposed technical direction, but it cannot originate orders, change position sizing, or bypass risk controls. The review fails closed when the API key is missing or the API request fails. It uses completed candle data only and does not fetch live news or external sentiment.

## Daily trading activity target

The example configuration sets a target of 6 trades per UTC day and a hard safety cap of 8. This is a target for monitoring, **not a forced minimum**: the bot must never lower signal quality or bypass risk filters to reach six trades. It also enforces a 15-minute minimum interval between entries. Daily counters reset at UTC midnight. The current counter is in-memory and resets if the process restarts; persistent trade-history reconciliation is still future work.

## Multi-strategy market analysis

The MT5 bot now combines independent rule-based votes in `strategy_engine.py`:

- EMA trend regime and fresh EMA crossover
- RSI + MACD momentum
- 20-bar range breakout
- RSI extreme / reversal-candle mean reversion
- Bullish and bearish engulfing candle patterns
- Tick-volume confirmation (tick volume is only a proxy in decentralized FX)
- Optional trained ML classifier vote when a model is available and confidence is sufficient

The engine reports BUY, SELL, or NEUTRAL with separate buy/sell scores and per-strategy explanations. Default thresholds are `min_score=4.0` and `min_edge=1.5` in `config.example.json`. Conflicting or weak votes produce NEUTRAL. Signals use the last completed candle, not the still-forming candle.

The ML model is optional for this ensemble: if a trained model is absent, technical strategy votes still run. The bot passes only completed MT5 candles to model inference; the currently forming candle is excluded. The scores are heuristic vote weights, **not probabilities or expected returns**. These rules are starting hypotheses; validate them with realistic costs, walk-forward tests, and demo forward-testing before relying on them.

## Current stage

**Prototype / paper mode.** The AI model must be trained on historical data before AI signals can be produced. Missing models cause the corresponding symbol to be skipped safely.

## GPT market review setup\n\nThe example configuration enables the advisory GPT review. Set the API key as an environment variable on the machine running the bot; never place it in `config.json`, source code, the browser, or GitHub:\n\n- PowerShell (current terminal): `$env:OPENAI_API_KEY="your-key"`\n- Windows (persist for new terminals): `setx OPENAI_API_KEY "your-key"`\n\nThe default API model is `gpt-6.2-sol`; override it with `gpt_review.model` after checking model availability for your API project. API usage is billed separately from a ChatGPT subscription. If the key is absent, GPT review fails closed and the bot skips candidate entries. The GPT reviewer is not a guarantee of accuracy and is not trained on your personal trading history.\n\n## Requirements

- Windows desktop or Windows VPS with MetaTrader 5 installed and logged into a demo account.
- Python 3.10+ (64-bit recommended).
- Dependencies in `requirements.txt`.

## Setup and train the AI

1. Copy `config.example.json` to `config.json`.
2. Adjust symbols and timeframe to the exact names available in the broker's MT5 Market Watch.
3. Install dependencies: `python -m pip install -r requirements.txt`.
4. Open MT5 and sign in. For initial work, use a demo account.
5. Export historical candles: `python export_mt5_data.py --config config.json --bars 30000`.
6. Train a separate real ML model for every configured symbol automatically:
   `python train_all.py --config config.json`
   This reads each `data/{symbol}_{timeframe}.csv`, trains a gradient-boosting classifier, writes a model and JSON diagnostics under `models/`, and skips symbols without sufficient history. You can also train one symbol manually with `python train_ai.py --csv data/EURUSD_M15.csv --output models/EURUSD_M15.joblib`.
7. Run the bot: `python bot.py --config config.json`.

Keep `enable_demo_orders` set to `false`. Start by reviewing paper signals and the training script's chronological holdout report.

## Model design

The training script creates labels from the future price move relative to current ATR, then uses a chronological 80/20 split (not a random shuffle) to reduce time leakage. It reports balanced accuracy and a class report on the holdout segment. A good-looking holdout score is not proof of future performance: repeat testing across multiple market regimes, use walk-forward validation, include realistic spread/commission/slippage, and monitor out-of-sample results.

Each symbol/timeframe needs its own model. Do not mix unrelated instruments or timeframes into one model without a deliberate, validated dataset design.

## Strategy and limitations

The AI model predicts directional classes; it does not forecast exact prices. Technical confirmation and risk filters can reject a prediction. ATR stop distance and 2R target are prototype defaults, not optimal settings.

This is a local Python process, not a hosted always-on service or finished GUI. Historical backtesting, walk-forward automation, economic-calendar/news analysis, portfolio correlation controls, persistent daily risk accounting, broker-specific filling-mode selection, monitoring, and a web dashboard remain future work.

Forex and crypto symbols are available only when the connected MT5 broker offers them. Crypto may be offered as CFDs, which are not the same as holding spot cryptocurrency.

## Safety and privacy

- `enable_demo_orders` is `false` in the example configuration.
- If demo execution is explicitly enabled, the program refuses to send orders unless MT5 reports `trade_mode == 0` (DEMO).
- There is no real-account execution mode.
- Never commit broker passwords, tokens, account credentials, or personal data.
- Risk limits are safeguards, not guarantees against gaps, slippage, rejected orders, outages, or broker errors.

## Project independence

This repository is the standalone home of JAVANA TRADER AI. It is not part of, and does not deploy to, the JAVANA website.


## Cost-aware historical backtesting

A conservative OHLC simulator is available in `backtest.py`. It uses completed-candle signals and enters at the next candle open, applies configurable spread/slippage/commission assumptions, sizes positions by a fixed fraction of equity, and assumes the stop is hit first if both stop and target are touched in the same candle.

Example:

```bash
python backtest.py --csv data/EURUSD_M15.csv --risk-pct 0.25 --spread-bps 1.0 --slippage-bps 1.0 --commission-bps 0.5
```

It writes a JSON summary and a trade-level CSV under `reports/`. Run this separately for each symbol/timeframe and test multiple non-overlapping historical periods. The simulator is deliberately conservative but remains an approximation: broker contract sizes, swaps, financing, gaps, variable spreads, liquidity, and execution rejections may differ. Do not optimize settings on the same period used to report performance. A strategy must pass walk-forward and demo forward-testing before any consideration of live deployment.
