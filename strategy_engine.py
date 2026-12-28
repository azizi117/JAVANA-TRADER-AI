"""Rule-based multi-strategy market analysis and consensus engine.

All decisions use the latest completed candle (the caller should pass MT5
rates including the forming candle; this module reads row -2).
This is a research signal engine, not a profitability guarantee.
"""
from __future__ import annotations

import math
import pandas as pd


def _safe(value, default=float("nan")):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def analyze_market(df: pd.DataFrame, ai_prediction: dict | None = None,
                   min_score: float = 4.0, min_edge: float = 1.5) -> dict | None:
    """Return a BUY/SELL/NEUTRAL consensus with per-strategy votes.

    Scores are weighted rule votes, not calibrated probabilities.
    """
    if len(df) < 60:
        return None
    cur = df.iloc[-2]
    prev = df.iloc[-3]
    required = ("close", "high", "low", "open", "ema20", "ema50",
                "rsi", "macd_hist", "atr")
    if any(_safe(cur.get(k)) != _safe(cur.get(k)) for k in required):
        return None

    close = _safe(cur.close)
    high = _safe(cur.high)
    low = _safe(cur.low)
    open_ = _safe(cur.open)
    atr = _safe(cur.atr)
    if close <= 0 or atr <= 0:
        return None

    buy = 0.0
    sell = 0.0
    votes = {}

    def vote(name: str, direction: str | None, weight: float, note: str):
        nonlocal buy, sell
        if direction == "BUY":
            buy += weight
        elif direction == "SELL":
            sell += weight
        votes[name] = {"signal": direction or "NEUTRAL", "weight": weight if direction else 0.0,
                       "note": note}

    # 1) Trend regime: EMA alignment and slope.
    if cur.ema20 > cur.ema50 and cur.close > cur.ema20:
        vote("trend", "BUY", 1.5, "EMA20 above EMA50; price above EMA20")
    elif cur.ema20 < cur.ema50 and cur.close < cur.ema20:
        vote("trend", "SELL", 1.5, "EMA20 below EMA50; price below EMA20")
    else:
        vote("trend", None, 1.5, "No aligned trend")

    # 2) Momentum: RSI regime plus MACD histogram.
    if cur.rsi >= 55 and cur.macd_hist > 0:
        vote("momentum", "BUY", 1.25, "RSI and MACD bullish")
    elif cur.rsi <= 45 and cur.macd_hist < 0:
        vote("momentum", "SELL", 1.25, "RSI and MACD bearish")
    else:
        vote("momentum", None, 1.25, "Momentum mixed")

    # 3) EMA crossover on the last completed candle.
    crossed_up = _safe(prev.ema20) <= _safe(prev.ema50) and cur.ema20 > cur.ema50
    crossed_down = _safe(prev.ema20) >= _safe(prev.ema50) and cur.ema20 < cur.ema50
    vote("ema_crossover", "BUY" if crossed_up else "SELL" if crossed_down else None,
         1.5, "Bullish crossover" if crossed_up else "Bearish crossover" if crossed_down else "No fresh crossover")

    # 4) Donchian-style breakout using only candles before the signal candle.
    lookback = df.iloc[-22:-2]
    if len(lookback) >= 20:
        upper = _safe(lookback.high.max())
        lower = _safe(lookback.low.min())
        breakout_up = close > upper
        breakout_down = close < lower
    else:
        breakout_up = breakout_down = False
    vote("breakout", "BUY" if breakout_up else "SELL" if breakout_down else None,
         1.5, "20-bar range breakout" if breakout_up or breakout_down else "Inside prior range")

    # 5) Mean reversion: only at stretched RSI extremes, opposing strong trend is avoided.
    if cur.rsi <= 25 and cur.close >= cur.open and cur.close > cur.ema20:
        mr = "BUY"
    elif cur.rsi >= 75 and cur.close <= cur.open and cur.close < cur.ema20:
        mr = "SELL"
    else:
        mr = None
    vote("mean_reversion", mr, 0.75, "Extreme RSI with reversal candle" if mr else "No qualified extreme")

    # 6) Candle / price action: engulfing body relative to prior body.
    prev_open = _safe(prev.open)
    prev_close = _safe(prev.close)
    bull_engulf = (close > open_ and prev_close < prev_open and
                   close >= prev_open and open_ <= prev_close)
    bear_engulf = (close < open_ and prev_close > prev_open and
                   close <= prev_open and open_ >= prev_close)
    vote("engulfing", "BUY" if bull_engulf else "SELL" if bear_engulf else None,
         1.0, "Bullish engulfing" if bull_engulf else "Bearish engulfing" if bear_engulf else "No engulfing pattern")

    # 7) Volume confirmation; tick volume is a proxy, not centralized FX volume.
    volume_col = "tick_volume" if "tick_volume" in df.columns else "volume" if "volume" in df.columns else None
    volume_direction = None
    if volume_col and len(df) >= 22:
        recent_vol = _safe(df.iloc[-2][volume_col])
        baseline = _safe(df.iloc[-22:-2][volume_col].mean())
        if baseline > 0 and recent_vol >= 1.25 * baseline:
            if close > open_:
                volume_direction = "BUY"
            elif close < open_:
                volume_direction = "SELL"
    vote("volume_confirmation", volume_direction, 0.75,
         "Elevated volume supports candle direction" if volume_direction else "No volume confirmation")

    # 8) Optional trained ML classifier: add a modest vote only when confident.
    if ai_prediction:
        label = int(ai_prediction.get("label", 0))
        confidence = _safe(ai_prediction.get("confidence"), 0.0)
        ml_side = "BUY" if label == 1 else "SELL" if label == -1 else None
        if ml_side and confidence >= 0.62:
            vote("machine_learning", ml_side, 1.5, f"Model confidence {confidence:.3f}")
        else:
            vote("machine_learning", None, 1.5, f"Model abstained / low confidence ({confidence:.3f})")

    edge = buy - sell
    if buy >= min_score and edge >= min_edge:
        side = "BUY"
    elif sell >= min_score and edge <= -min_edge:
        side = "SELL"
    else:
        side = "NEUTRAL"

    return {
        "side": side,
        "buy_score": round(buy, 2),
        "sell_score": round(sell, 2),
        "edge": round(edge, 2),
        "atr": atr,
        "close": close,
        "rsi": _safe(cur.rsi),
        "strategies": votes,
        "candle_time": int(cur.time) if "time" in df.columns else None,
    }
