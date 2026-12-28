#!/usr/bin/env python3
"""Primary GPT market decision engine for JAVANA Trader.

GPT proposes BUY/SELL/NEUTRAL from supplied completed candles. It cannot
execute orders or alter the deterministic risk limits in bot.py. Fail closed.
"""
from __future__ import annotations

import json
import logging
import math
import os
import urllib.error
import urllib.request

API_URL = "https://api.openai.com/v1/responses"


def decide_market(symbol: str, timeframe: str, frame,
                  technical_context: dict | None = None,
                  ml_prediction: dict | None = None,
                  model: str = "gpt-6.2-sol") -> dict:
    """Return a validated GPT decision; missing API or malformed output => NEUTRAL."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return {"action": "NEUTRAL", "confidence": 0.0,
                "rationale": "OPENAI_API_KEY is not configured.", "risk_flags": ["api_key_missing"]}

    cols = [c for c in ("time", "open", "high", "low", "close", "tick_volume",
                        "ema20", "ema50", "rsi", "macd_hist", "atr") if c in frame.columns]
    candles = frame[cols].tail(60).copy()
    candles = candles.astype(object).where(candles.notna(), None)
    if "time" in candles.columns:
        candles["time"] = candles["time"].astype(str)
    payload = {
        "symbol": symbol,
        "timeframe": timeframe,
        "candles_are_completed": True,
        "candles": candles.to_dict(orient="records"),
        "technical_strategy_consensus": technical_context,
        "trained_ml_prediction": ml_prediction,
    }
    instructions = (
        "You are the primary analytical decision engine for a cautious trading research bot. "
        "Analyze only the supplied completed-candle data and the supplied technical/ML context. "
        "Do not claim access to live news, order books, macro calendars, or data not supplied. "
        "Choose BUY, SELL, or NEUTRAL. Prefer NEUTRAL when evidence is mixed, stale, insufficient, "
        "or uncertain. Never force a trade to meet a daily quota. Do not promise profit. "
        "Do not set leverage, position size, or override risk limits. The host application alone "
        "calculates position size, stop loss and take profit and checks spread, exposure and loss "
        "limits. Return only JSON with action (BUY/SELL/NEUTRAL), confidence (number 0..1), "
        "rationale (max 300 chars), and risk_flags (array of short strings)."
    )
    body = json.dumps({
        "model": model,
        "instructions": instructions,
        "input": json.dumps(payload, separators=(",", ":"), default=str),
        "max_output_tokens": 260,
        "store": False,
    }).encode("utf-8")
    request = urllib.request.Request(
        API_URL, data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
        parts = []
        for item in result.get("output", []):
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "output_text":
                        parts.append(part.get("text", ""))
        decision = json.loads("\n".join(parts).strip())
        action = decision.get("action")
        confidence = float(decision.get("confidence", 0))
        if action not in {"BUY", "SELL", "NEUTRAL"} or not math.isfinite(confidence):
            raise ValueError("Invalid action or confidence")
        confidence = min(1.0, max(0.0, confidence))
        flags = decision.get("risk_flags", [])
        if not isinstance(flags, list):
            raise ValueError("risk_flags must be an array")
        return {
            "action": action,
            "confidence": confidence,
            "rationale": str(decision.get("rationale", "No rationale returned"))[:300],
            "risk_flags": [str(flag)[:80] for flag in flags[:8]],
        }
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        logging.error("GPT decision failed for %s: %s", symbol, exc)
        return {"action": "NEUTRAL", "confidence": 0.0,
                "rationale": f"GPT unavailable; fail-closed ({type(exc).__name__}).",
                "risk_flags": ["gpt_unavailable"]}
    except Exception as exc:
        logging.exception("Unexpected GPT decision error for %s", symbol)
        return {"action": "NEUTRAL", "confidence": 0.0,
                "rationale": f"GPT error; fail-closed ({type(exc).__name__}).",
                "risk_flags": ["gpt_error"]}
