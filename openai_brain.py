#!/usr/bin/env python3
"""Advisory-only OpenAI market-signal reviewer for JAVANA Trader.

This module can veto a technical signal; it cannot create or execute orders.
The API key is read only from the server/terminal environment.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

API_URL = "https://api.openai.com/v1/responses"


def review_signal(symbol: str, timeframe: str, proposed_side: str, frame,
                  model: str = "gpt-6.2-sol") -> tuple[bool, str]:
    """Return (approved, explanation). Fail closed if the API is unavailable."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return False, "OPENAI_API_KEY is not configured; GPT review is unavailable."

    cols = [c for c in ("time", "open", "high", "low", "close", "tick_volume",
                        "ema20", "ema50", "rsi", "macd_hist", "atr") if c in frame.columns]
    candles = frame[cols].tail(40).copy()
    candles = candles.astype(object).where(candles.notna(), None)
    if "time" in candles.columns:
        candles["time"] = candles["time"].astype(str)
    payload = {
        "symbol": symbol,
        "timeframe": timeframe,
        "proposed_direction": proposed_side,
        "completed_candles_only": True,
        "candles": candles.where(candles.notna(), None).to_dict(orient="records"),
    }
    instructions = (
        "You are a cautious market-risk reviewer. Review the supplied completed-candle "
        "snapshot for consistency with the proposed direction. This is uncertain market "
        "analysis, not a prediction guarantee. Do not invent news or external facts. "
        "Return ONLY valid JSON with keys approved (boolean), direction (BUY, SELL, or NEUTRAL), "
        "and rationale (string, at most 240 characters). Approve only if the proposed direction "
        "is supported by the supplied data; otherwise reject. Never recommend leverage or "
        "increase risk. You cannot place orders."
    )
    body = json.dumps({
        "model": model,
        "instructions": instructions,
        "input": json.dumps(payload, separators=(",", ":"), default=str),
        "max_output_tokens": 180,
        "store": False,
    }).encode("utf-8")
    request = urllib.request.Request(
        API_URL, data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
        text_parts = []
        for item in result.get("output", []):
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "output_text":
                        text_parts.append(part.get("text", ""))
        raw = "\n".join(text_parts).strip()
        decision = json.loads(raw)
        approved = (
            decision.get("approved") is True
            and decision.get("direction") == proposed_side
        )
        rationale = str(decision.get("rationale", "No rationale returned"))[:240]
        return approved, rationale
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        logging.error("GPT market review failed for %s: %s", symbol, exc)
        return False, f"GPT review unavailable; signal blocked ({type(exc).__name__})."
    except Exception as exc:
        logging.exception("Unexpected GPT review error for %s", symbol)
        return False, f"GPT review error; signal blocked ({type(exc).__name__})."
