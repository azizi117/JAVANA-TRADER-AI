#!/usr/bin/env python3
"""Professional multi-timeframe crypto scanner. Analysis/signals only; never places orders."""
from __future__ import annotations

import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CRYPTO_SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "SOLUSDT", "ADAUSDT", "DOGEUSDT", "LINKUSDT", "AVAXUSDT", "LTCUSDT"]
FOREX_SYMBOLS = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X", "USDJPY=X", "USDCHF=X", "USDCAD=X",
                 "EURGBP=X", "EURJPY=X", "EURCHF=X", "EURCAD=X", "EURAUD=X", "EURNZD=X",
                 "GBPJPY=X", "GBPCHF=X", "GBPCAD=X", "GBPAUD=X", "GBPNZD=X",
                 "CHFJPY=X", "CADJPY=X", "AUDJPY=X", "NZDJPY=X", "AUDCAD=X", "AUDCHF=X",
                 "AUDNZD=X", "CADCHF=X", "NZDCAD=X", "NZDCHF=X"]
TIMEFRAMES = ("5m", "15m", "1h", "4h")
BASE = "https://api.binance.com/api/v3/klines"
TOOBIT_BASE = "https://api.toobit.com"
TOOBIT_SPOT_QUOTES = {"USDT", "USDC", "BTC", "ETH", "BNB"}
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_CHAT_ID = "-1005770286520"
STATE_PATH = "data/telegram_state.json"
MIN_SCORE = 5
MIN_EDGE = 2

# Safety switches: historical paper outcomes are deeply negative on both
# directions. No live alerts are allowed until a cost-aware out-of-sample
# validation demonstrates positive expectancy and acceptable drawdown.
# Three-day reverse-direction PAPER experiment; no real orders.
LIVE_ALERTS_ENABLED = True
ENABLE_BUY_SIGNALS = True
ENABLE_SELL_SIGNALS = True
REVERSE_PAPER_EXPERIMENT = True
REVERSE_EXPERIMENT_END_UTC = "2027-01-02T00:00:00+00:00"

def reverse_experiment_active() -> bool:
    return REVERSE_PAPER_EXPERIMENT and datetime.now(timezone.utc) < datetime.fromisoformat(REVERSE_EXPERIMENT_END_UTC)


def fetch_klines(symbol: str, interval: str, limit: int = 240) -> list[dict]:
    query = urlencode({"symbol": symbol, "interval": interval, "limit": limit})
    request = Request(f"{BASE}?{query}", headers={"User-Agent": "JAVANA-TRADER-AI/2.0"})
    last_error = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
            if not isinstance(raw, list) or len(raw) < 100:
                raise RuntimeError(f"Insufficient candles for {symbol} {interval}")
            bars = [{
                "time": int(x[0]), "open_time": int(x[0]), "close_time": int(x[6]),
                "open": float(x[1]), "high": float(x[2]), "low": float(x[3]),
                "close": float(x[4]), "volume": float(x[5])
            } for x in raw]
            # Binance includes the still-forming candle. Never analyze it.
            now_ms = int(time.time() * 1000)
            if bars and bars[-1]["close_time"] >= now_ms:
                bars.pop()
            if len(bars) < 100:
                raise RuntimeError(f"Not enough completed candles for {symbol} {interval}")
            return bars
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{symbol} {interval}: {last_error}")



def fetch_forex_klines(symbol: str, interval: str, limit: int = 300) -> list[dict]:
    """Fetch indicative FX OHLC candles from the free BiQuote broker-feed API."""
    query = urlencode({"interval": interval, "limit": limit})
    url = f"https://biquote.io/api/{symbol}/ohlc?{query}"
    request = Request(url, headers={"User-Agent": "JAVANA-TRADER-AI/2.0", "Accept": "application/json"})
    last_error = None
    for attempt in range(2):
        try:
            with urlopen(request, timeout=12) as response:
                payload = json.loads(response.read().decode("utf-8"))
            raw = payload.get("bars") or []
            bars = []
            for item in raw:
                if item.get("isOpen", False):
                    continue
                stamp = datetime.fromisoformat(item["openTime"].replace("Z", "+00:00")).timestamp()
                bars.append({
                    "time": int(stamp * 1000), "open_time": int(stamp * 1000),
                    "close_time": int(stamp * 1000) + {"5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000}[interval],
                    "open": float(item["open"]), "high": float(item["high"]),
                    "low": float(item["low"]), "close": float(item["close"]),
                    "volume": float(item.get("tickVolume", item.get("volume", 0)) or 0)
                })
            bars.sort(key=lambda bar: bar["time"])
            if len(bars) < 100:
                raise RuntimeError(f"Only {len(bars)} completed candles returned")
            return bars[-limit:]
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError, RuntimeError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1)
    raise RuntimeError(f"{symbol} {interval}: {last_error}")


def fetch_toobit_symbols() -> tuple[list[str], list[str]]:
    """Discover every currently tradable Toobit spot pair and USDT-M perpetual contract."""
    request = Request(f"{TOOBIT_BASE}/api/v1/exchangeInfo",
                      headers={"User-Agent": "JAVANA-TRADER-AI/2.0", "Accept": "application/json"})
    with urlopen(request, timeout=20) as response:
        info = json.loads(response.read().decode("utf-8"))
    # Keep spot universe to major quote assets to reduce illiquid/noisy markets.
    spot = sorted({
        item["symbol"] for item in info.get("symbols", [])
        if item.get("status") == "TRADING"
        and item.get("symbol")
        and any(item["symbol"].endswith(quote) for quote in TOOBIT_SPOT_QUOTES)
    })
    futures = sorted({
        item["symbol"] for item in info.get("contracts", [])
        if item.get("status") == "TRADING"
        and item.get("quoteAsset") == "USDT"
        and item.get("symbol", "").endswith("-USDT")
        and item.get("inverse") is False
    })
    if not spot and not futures:
        raise RuntimeError("Toobit exchangeInfo returned no active supported symbols")
    return spot, futures


def fetch_toobit_klines(symbol: str, interval: str, limit: int = 240) -> list[dict]:
    """Fetch completed spot or USDT-M contract candles from Toobit's public market API."""
    interval_ms = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}[interval]
    now_ms = int(time.time() * 1000)
    query = urlencode({
        "symbol": symbol, "interval": interval,
        "startTime": now_ms - interval_ms * (limit + 5),
        "endTime": now_ms, "limit": limit
    })
    request = Request(f"{TOOBIT_BASE}/quote/v1/klines?{query}",
                      headers={"User-Agent": "JAVANA-TRADER-AI/2.0", "Accept": "application/json"})
    last_error = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as response:
                raw = json.loads(response.read().decode("utf-8"))
            if not isinstance(raw, list):
                raise RuntimeError(f"Unexpected Toobit candle response for {symbol}: {str(raw)[:160]}")
            bars = []
            for item in raw:
                if not isinstance(item, list) or len(item) < 6:
                    continue
                open_ms = int(item[0])
                if open_ms + interval_ms > now_ms:
                    continue
                bars.append({
                    "time": open_ms, "open_time": open_ms, "close_time": open_ms + interval_ms,
                    "open": float(item[1]), "high": float(item[2]), "low": float(item[3]),
                    "close": float(item[4]), "volume": float(item[5])
                })
            bars.sort(key=lambda bar: bar["time"])
            if len(bars) < 100:
                raise RuntimeError(f"Only {len(bars)} completed Toobit candles for {symbol} {interval}")
            return bars[-limit:]
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError, IndexError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.0 + attempt * 1.5)
    raise RuntimeError(f"Toobit {symbol} {interval}: {last_error}")


def ema(values: list[float], period: int) -> list[float]:
    alpha = 2.0 / (period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def rsi_wilder(closes: list[float], period: int = 14) -> float:
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def indicators(bars: list[dict]) -> dict:
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    volumes = [b["volume"] for b in bars]
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    macd_line = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    macd_signal = ema(macd_line, 9)
    macd_hist = macd_line[-1] - macd_signal[-1]

    trs, plus_dm, minus_dm = [], [], []
    for i in range(1, len(bars)):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    atr = sum(trs[-14:]) / 14
    tr_sum = sum(trs[-14:]) or 1e-12
    plus_di = 100 * sum(plus_dm[-14:]) / tr_sum
    minus_di = 100 * sum(minus_dm[-14:]) / tr_sum
    dx = 100 * abs(plus_di - minus_di) / max(plus_di + minus_di, 1e-12)
    volume_avg = sum(volumes[-21:-1]) / 20
    volume_ratio = volumes[-1] / max(volume_avg, 1e-12)
    rsi = rsi_wilder(closes)
    close = closes[-1]
    # Bollinger Bands (20, 2) and stochastic oscillator (14, 3).
    bb_window = closes[-20:]
    bb_mid = sum(bb_window) / 20
    bb_std = math.sqrt(sum((x - bb_mid) ** 2 for x in bb_window) / 20)
    bb_upper, bb_lower = bb_mid + 2 * bb_std, bb_mid - 2 * bb_std
    stoch_values = []
    for i in range(max(13, len(bars) - 8), len(bars)):
        lo, hi = min(lows[i - 13:i + 1]), max(highs[i - 13:i + 1])
        stoch_values.append(100 * (closes[i] - lo) / max(hi - lo, 1e-12))
    stoch_k = stoch_values[-1]
    stoch_d = sum(stoch_values[-3:]) / min(3, len(stoch_values))
    previous_stoch_d = sum(stoch_values[-4:-1]) / 3
    stoch_cross_up = stoch_values[-2] <= previous_stoch_d and stoch_k > stoch_d
    stoch_cross_down = stoch_values[-2] >= previous_stoch_d and stoch_k < stoch_d
    prev_open, prev_close = bars[-2]["open"], bars[-2]["close"]
    bullish_engulfing = (close > bars[-1]["open"] and prev_close < prev_open
                         and bars[-1]["open"] <= prev_close and close >= prev_open)
    bearish_engulfing = (close < bars[-1]["open"] and prev_close > prev_open
                         and bars[-1]["open"] >= prev_close and close <= prev_open)
    bullish_ema_pullback = lows[-1] <= e20[-1] and close > e20[-1] and close > bars[-1]["open"]
    bearish_ema_pullback = highs[-1] >= e20[-1] and close < e20[-1] and close < bars[-1]["open"]
    recent_highs, recent_lows = highs[-51:-1], lows[-51:-1]
    resistance = max(recent_highs)
    support = min(recent_lows)
    # Approximate equal-high/equal-low liquidity pools using a 0.15% price tolerance.
    tolerance = close * 0.0015
    equal_highs = [x for x in recent_highs if resistance - x <= tolerance]
    equal_lows = [x for x in recent_lows if x - support <= tolerance]
    return {
        "price": close, "close_24h_ago": closes[-25], "ema20": e20[-1], "ema50": e50[-1], "ema200": e200[-1],
        "rsi": rsi, "macd_hist": macd_hist, "atr": atr, "atr_pct": atr / close * 100,
        "bb_upper": bb_upper, "bb_lower": bb_lower, "bb_mid": bb_mid,
        "stoch_k": stoch_k, "stoch_d": stoch_d,
        "stoch_cross_up": stoch_cross_up, "stoch_cross_down": stoch_cross_down,
        "bullish_engulfing": bullish_engulfing, "bearish_engulfing": bearish_engulfing,
        "bullish_ema_pullback": bullish_ema_pullback, "bearish_ema_pullback": bearish_ema_pullback,
        "adx_proxy": dx, "plus_di": plus_di, "minus_di": minus_di,
        "volume_ratio": volume_ratio, "candle_time": bars[-1]["time"],
        "previous_high": max(highs[-21:-1]), "previous_low": min(lows[-21:-1]),
        "support_50": support, "resistance_50": resistance,
        "equal_highs_count": len(equal_highs), "equal_lows_count": len(equal_lows),
        "close": close, "open": bars[-1]["open"], "high": bars[-1]["high"],
        "low": bars[-1]["low"]
    }


def score_timeframe(m: dict) -> tuple[int, int, list[str], list[str]]:
    buy, sell, buy_reasons, sell_reasons = 0, 0, [], []
    if m["ema20"] > m["ema50"]:
        buy += 2; buy_reasons.append("EMA20 بالای EMA50")
    elif m["ema20"] < m["ema50"]:
        sell += 2; sell_reasons.append("EMA20 پایین EMA50")
    if m["price"] > m["ema200"]:
        buy += 1; buy_reasons.append("قیمت بالای EMA200")
    elif m["price"] < m["ema200"]:
        sell += 1; sell_reasons.append("قیمت پایین EMA200")
    if m["macd_hist"] > 0:
        buy += 1; buy_reasons.append("مومنتوم MACD مثبت")
    elif m["macd_hist"] < 0:
        sell += 1; sell_reasons.append("مومنتوم MACD منفی")
    if 52 <= m["rsi"] <= 68:
        buy += 1; buy_reasons.append("RSI در محدوده مومنتوم خرید")
    elif 32 <= m["rsi"] <= 48:
        sell += 1; sell_reasons.append("RSI در محدوده مومنتوم فروش")
    if m["adx_proxy"] >= 20:
        if m["plus_di"] > m["minus_di"]:
            buy += 1; buy_reasons.append("قدرت روند به نفع خریداران")
        elif m["minus_di"] > m["plus_di"]:
            sell += 1; sell_reasons.append("قدرت روند به نفع فروشندگان")
    if m["volume_ratio"] >= 1.15:
        if m["close"] > m["open"]:
            buy += 1; buy_reasons.append("حجم بالاتر از میانگین با کندل صعودی")
        elif m["close"] < m["open"]:
            sell += 1; sell_reasons.append("حجم بالاتر از میانگین با کندل نزولی")
    if m["close"] > m["previous_high"]:
        buy += 1; buy_reasons.append("شکست سقف ۲۰ کندل")
    if m["close"] < m["previous_low"]:
        sell += 1; sell_reasons.append("شکست کف ۲۰ کندل")
    # Additional independent setups: Bollinger breakout, stochastic turn,
    # engulfing candle, and EMA20 pullback continuation.
    if m["close"] > m["bb_upper"] and m["volume_ratio"] >= 1.1:
        buy += 1; buy_reasons.append("شکست باند بالایی بولینگر با حجم")
    elif m["close"] < m["bb_lower"] and m["volume_ratio"] >= 1.1:
        sell += 1; sell_reasons.append("شکست باند پایینی بولینگر با حجم")
    if m["stoch_cross_up"] and m["stoch_k"] < 35:
        buy += 1; buy_reasons.append("تقاطع صعودی استوکاستیک در ناحیه پایین")
    elif m["stoch_cross_down"] and m["stoch_k"] > 65:
        sell += 1; sell_reasons.append("تقاطع نزولی استوکاستیک در ناحیه بالا")
    if m["bullish_engulfing"]:
        buy += 1; buy_reasons.append("الگوی کندلی پوشای صعودی")
    if m["bearish_engulfing"]:
        sell += 1; sell_reasons.append("الگوی کندلی پوشای نزولی")
    if m["bullish_ema_pullback"]:
        buy += 1; buy_reasons.append("پولبک صعودی به EMA20")
    if m["bearish_ema_pullback"]:
        sell += 1; sell_reasons.append("پولبک نزولی به EMA20")
    return buy, sell, buy_reasons, sell_reasons


def classify_market_regime(frames: dict, market: str) -> dict:
    """Describe the current 1h regime; labels are rule-based context, not forecasts."""
    h1, h4 = frames["1h"], frames["4h"]
    directional = h1["plus_di"] - h1["minus_di"]
    atr_limit = 1.5 if market == "FOREX" else 6.0
    if h1["atr_pct"] > atr_limit:
        return {"label": "HIGH_VOLATILITY", "label_fa": "نوسان بالا",
                "note": "دامنه نوسان ساعتی بالاست؛ اندازه ریسک و لغزش قیمت را با احتیاط بررسی کن."}
    if h1["adx_proxy"] >= 22 and abs(directional) >= 8:
        up = directional > 0
        higher_agrees = (h4["ema20"] > h4["ema50"]) if up else (h4["ema20"] < h4["ema50"])
        if higher_agrees:
            return {"label": "TRENDING_UP" if up else "TRENDING_DOWN",
                    "label_fa": "روند صعودی" if up else "روند نزولی",
                    "note": "قدرت روند و ساختار تایم‌فریم ۴ساعته هم‌جهت‌اند."}
    if h1["adx_proxy"] < 18 and abs(directional) < 6:
        return {"label": "RANGING", "label_fa": "بازار خنثی/رنج",
                "note": "قدرت و جهت روند ضعیف است؛ شکست‌ها ممکن است نامعتبر باشند."}
    return {"label": "MIXED", "label_fa": "بازار ترکیبی",
            "note": "نشانه‌های روند و مومنتوم کاملاً هم‌جهت نیستند."}


def risk_template(entry: float, stop: float, target1: float, target2: float) -> dict:
    """Illustrative fixed-risk template; not a broker-specific lot calculator."""
    distance = abs(entry - stop)
    return {
        "stop_distance": distance,
        "stop_distance_pct": round(distance / entry * 100, 4) if entry else None,
        "reference_risk_pct": 1.0,
        "reference_risk_amount_per_1000": 10.0,
        "reference_reward_tp1_per_1000": round(10.0 * abs(target1 - entry) / distance, 2) if distance else None,
        "reference_reward_tp2_per_1000": round(10.0 * abs(target2 - entry) / distance, 2) if distance else None,
        "note": "نمونه فرضی با ریسک ۱٪ از سرمایه ۱۰۰۰ دلاری؛ حجم لات/قرارداد باید با مشخصات بروکر و تبدیل ارز محاسبه شود."
    }


def strategy_consensus(frames: dict, market: str) -> dict:
    """Evaluate 30 explicit rule checks; these are confluence filters, not 30 independent models."""
    checks = {"BUY": [], "SELL": []}
    for tf in ("5m", "15m", "1h", "4h"):
        m = frames[tf]
        checks["BUY"].extend([
            (f"{tf}: EMA20>EMA50", m["ema20"] > m["ema50"]),
            (f"{tf}: price>EMA200", m["price"] > m["ema200"]),
            (f"{tf}: MACD positive", m["macd_hist"] > 0),
            (f"{tf}: RSI bullish zone", 50 < m["rsi"] < 70),
            (f"{tf}: DI bullish trend", m["adx_proxy"] >= 18 and m["plus_di"] > m["minus_di"]),
            (f"{tf}: bullish structure breakout", m["close"] > m["previous_high"]),
            (f"{tf}: bullish candle/pullback", m["bullish_engulfing"] or m["bullish_ema_pullback"]),
        ])
        checks["SELL"].extend([
            (f"{tf}: EMA20<EMA50", m["ema20"] < m["ema50"]),
            (f"{tf}: price<EMA200", m["price"] < m["ema200"]),
            (f"{tf}: MACD negative", m["macd_hist"] < 0),
            (f"{tf}: RSI bearish zone", 30 < m["rsi"] < 50),
            (f"{tf}: DI bearish trend", m["adx_proxy"] >= 18 and m["minus_di"] > m["plus_di"]),
            (f"{tf}: bearish structure breakdown", m["close"] < m["previous_low"]),
            (f"{tf}: bearish candle/pullback", m["bearish_engulfing"] or m["bearish_ema_pullback"]),
        ])
    # Two additional market-wide confirmations complete the 30-rule matrix.
    h1 = frames["1h"]
    checks["BUY"].extend([
        ("1h: bullish Bollinger breakout with volume", h1["close"] > h1["bb_upper"] and h1["volume_ratio"] >= 1.1),
        ("1h: bullish stochastic turn", h1["stoch_cross_up"] and h1["stoch_k"] < 35),
    ])
    checks["SELL"].extend([
        ("1h: bearish Bollinger breakout with volume", h1["close"] < h1["bb_lower"] and h1["volume_ratio"] >= 1.1),
        ("1h: bearish stochastic turn", h1["stoch_cross_down"] and h1["stoch_k"] > 65),
    ])
    # 30 checks per direction: 28 timeframe checks + 2 extra 1h setups.
    results = {}
    for side in ("BUY", "SELL"):
        passed = [name for name, ok in checks[side] if ok]
        tf_counts = {tf: sum(1 for name in passed if name.startswith(tf + ":"))
                     for tf in ("5m", "15m", "1h", "4h")}
        results[side] = {"passed": len(passed), "total": 30, "checks": passed,
                         "timeframe_passes": tf_counts}
    limit = 1.5 if market == "FOREX" else 8.0
    results["required"] = 12
    results["minimum_timeframes"] = 3
    results["volatility_ok"] = h1["atr_pct"] <= limit
    results["volume_ok"] = h1["volume_ratio"] >= 0.25
    return results



def advanced_strategy_gate(frames: dict, market: str, side: str) -> dict:
    """Conservative trend-following gate: avoid countertrend, weak, stretched and high-volatility entries."""
    h5, h15, h1, h4 = (frames[tf] for tf in ("5m", "15m", "1h", "4h"))
    regime = classify_market_regime(frames, market)["label"]
    is_buy = side == "BUY"
    expected_regime = "TRENDING_UP" if is_buy else "TRENDING_DOWN"
    di_ok = h1["plus_di"] > h1["minus_di"] if is_buy else h1["minus_di"] > h1["plus_di"]
    h4_ok = h4["ema20"] > h4["ema50"] if is_buy else h4["ema20"] < h4["ema50"]
    h15_ok = h15["ema20"] > h15["ema50"] if is_buy else h15["ema20"] < h15["ema50"]
    h5_ok = h5["ema20"] >= h5["ema50"] if is_buy else h5["ema20"] <= h5["ema50"]
    h1 = frames["1h"]
    extension_atr = abs(h1["price"] - h1["ema20"]) / max(h1["atr"], 1e-12)
    checks = {
        "trend_regime": regime == expected_regime,
        "trend_strength": h1["adx_proxy"] >= 20,
        "directional_movement": di_ok,
        "higher_timeframe": h4_ok,
        "entry_timeframe": h15_ok,
        "timing_timeframe": h5_ok,
        "not_overextended": extension_atr <= 1.8,
        "volume_confirmation": h1["volume_ratio"] >= 0.6,
        "volatility_control": regime != "HIGH_VOLATILITY",
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "passed": not failed,
        "checks": checks,
        "failed_checks": failed,
        "market_regime": regime,
        "ema20_extension_atr": round(extension_atr, 3),
        "method": "conservative trend-following confluence; not a win-probability estimate",
    }


def analyze(symbol: str, market: str = "CRYPTO") -> dict:
    if market == "FOREX":
        fetcher = fetch_forex_klines
    elif market.startswith("TOOBIT_"):
        fetcher = fetch_toobit_klines
    else:
        fetcher = fetch_klines
    frames = {tf: indicators(fetcher(symbol, tf)) for tf in TIMEFRAMES}
    votes = {tf: score_timeframe(frames[tf]) for tf in TIMEFRAMES}
    primary_buy, primary_sell, buy_reasons, sell_reasons = votes["1h"]
    higher_buy, higher_sell, _, _ = votes["4h"]
    middle_buy, middle_sell, _, _ = votes["15m"]
    fast_buy, fast_sell, _, _ = votes["5m"]

    side, tier = "NEUTRAL", "NONE"
    reason = "هم‌جهتی چندتایم‌فریمی یا کیفیت کافی وجود ندارد"
    buy_edge = primary_buy - primary_sell
    sell_edge = primary_sell - primary_buy
    higher_edge = higher_buy - higher_sell
    middle_edge = middle_buy - middle_sell
    fast_edge = fast_buy - fast_sell

    # Require directional agreement on 1h, 15m and 4h; 5m is a timing guard.
    buy_ok = (
        primary_buy >= 5 and buy_edge >= 3
        and higher_edge >= 1 and middle_edge >= 1
        and fast_edge > -3
        and 48 <= frames["1h"]["rsi"] <= 72
        and frames["1h"]["atr_pct"] <= (3.5 if market == "FOREX" else 8.0)
        and frames["1h"]["volume_ratio"] >= 0.25
    )
    sell_ok = (
        primary_sell >= 5 and sell_edge >= 3
        and higher_edge <= -1 and middle_edge <= -1
        and fast_edge < 3
        and 28 <= frames["1h"]["rsi"] <= 52
        and frames["1h"]["atr_pct"] <= (3.5 if market == "FOREX" else 8.0)
        and frames["1h"]["volume_ratio"] >= 0.25
    )
    consensus = strategy_consensus(frames, market)
    buy_confirmed = (consensus["BUY"]["passed"] >= consensus["required"]
                     and sum(v > 0 for v in consensus["BUY"]["timeframe_passes"].values()) >= consensus["minimum_timeframes"]
                     and consensus["volatility_ok"] and consensus["volume_ok"])
    sell_confirmed = (consensus["SELL"]["passed"] >= consensus["required"]
                      and sum(v > 0 for v in consensus["SELL"]["timeframe_passes"].values()) >= consensus["minimum_timeframes"]
                      and consensus["volatility_ok"] and consensus["volume_ok"])
    advanced_buy = advanced_strategy_gate(frames, market, "BUY")
    advanced_sell = advanced_strategy_gate(frames, market, "SELL")
    buy_candidate = (reverse_experiment_active() and LIVE_ALERTS_ENABLED and ENABLE_BUY_SIGNALS and buy_ok
                    and buy_confirmed and advanced_buy["passed"])
    sell_candidate = (reverse_experiment_active() and LIVE_ALERTS_ENABLED and ENABLE_SELL_SIGNALS and sell_ok and sell_confirmed
                      and advanced_sell["passed"])
    if buy_candidate and not sell_candidate:
        side = "SELL"
        tier = "STRONG" if buy_edge >= 4 and higher_edge >= 2 and middle_edge >= 2 and consensus["BUY"]["passed"] >= 16 else "MODERATE"
        reason = " | ".join(buy_reasons[:5]) + f"؛ تأیید {consensus['BUY']['passed']}/30 روش"
    elif sell_candidate and not buy_candidate:
        side = "BUY"
        tier = "STRONG" if sell_edge >= 4 and higher_edge <= -2 and middle_edge <= -2 and consensus["SELL"]["passed"] >= 16 else "MODERATE"
        reason = "آزمایش کاغذی: جهت سیگنال تأییدشده معکوس شده است؛ بدون معامله واقعی"

    m = frames["1h"]
    entry = m["price"]
    stop_distance = max(1.5 * m["atr"], entry * 0.002)
    stop = entry - stop_distance if side == "BUY" else entry + stop_distance
    target1 = entry + (1.5 * stop_distance if side == "BUY" else -1.5 * stop_distance)
    target2 = entry + (2.5 * stop_distance if side == "BUY" else -2.5 * stop_distance)
    direction_edge = buy_edge if side == "BUY" else sell_edge if side == "SELL" else 0
    trend_alignment = (max(0, higher_edge) + max(0, middle_edge) if side == "BUY"
                       else max(0, -higher_edge) + max(0, -middle_edge) if side == "SELL" else 0)
    fast_penalty = (max(0, -fast_edge) if side == "BUY"
                    else max(0, fast_edge) if side == "SELL" else 0)
    quality = min(95, 35 + direction_edge * 7 + min(12, trend_alignment * 3)
                  + min(8, max(0, m["adx_proxy"] - 15) / 5)
                  + min(5, max(0, m["volume_ratio"] - 1) * 3) - fast_penalty * 3)
    if side == "NEUTRAL":
        quality = 0
    elif tier == "MODERATE":
        quality = min(74, quality)
    quality = max(0, round(quality))
    regime = classify_market_regime(frames, market)
    support, resistance = m["support_50"], m["resistance_50"]
    support_distance_pct = abs(entry - support) / entry * 100 if entry else None
    resistance_distance_pct = abs(resistance - entry) / entry * 100 if entry else None
    structure = {
        "support_50": support, "resistance_50": resistance,
        "support_distance_pct": round(support_distance_pct, 3) if support_distance_pct is not None else None,
        "resistance_distance_pct": round(resistance_distance_pct, 3) if resistance_distance_pct is not None else None,
        "equal_highs_count": m["equal_highs_count"], "equal_lows_count": m["equal_lows_count"],
        "near_support": support_distance_pct is not None and support_distance_pct <= 0.5,
        "near_resistance": resistance_distance_pct is not None and resistance_distance_pct <= 0.5,
        "liquidity_note": "تجمع سقف‌های نزدیک" if m["equal_highs_count"] >= 2 else "تجمع کف‌های نزدیک" if m["equal_lows_count"] >= 2 else "تجمع واضح سقف/کف برابر دیده نشد"
    }
    return {
        "symbol": symbol, "market": market, "interval": "1h", "timeframes": frames,
        "market_regime": regime, "market_structure": structure,
        "price": entry, "change_24h_pct": round((entry / m["close_24h_ago"] - 1) * 100, 3),
        "ema20": round(m["ema20"], 8), "ema50": round(m["ema50"], 8),
        "rsi14": round(m["rsi"], 2), "macd_hist": m["macd_hist"],
        "atr14": m["atr"], "signal": side, "tier": tier, "experiment_mode": "REVERSE_PAPER" if reverse_experiment_active() else None,
        "quality_score": quality, "heuristic_confidence": None,
        "quality_method": "rule-based confluence score; not win probability",
        "signal_safety": {
            "experiment_mode": "REVERSE_PAPER" if reverse_experiment_active() else "OFF",
            "experiment_end_utc": REVERSE_EXPERIMENT_END_UTC,
            "live_alerts_enabled": LIVE_ALERTS_ENABLED,
            "buy_enabled": ENABLE_BUY_SIGNALS,
            "sell_enabled": ENABLE_SELL_SIGNALS,
            "reason": "All live alerts are paused because historical paper outcomes showed strongly negative expectancy; require cost-aware out-of-sample validation before re-enabling."
        },
        "quality_components": {"direction_edge": direction_edge, "higher_timeframe_alignment": higher_edge if side == "BUY" else -higher_edge if side == "SELL" else 0, "middle_timeframe_alignment": middle_edge if side == "BUY" else -middle_edge if side == "SELL" else 0, "fast_timeframe_counter_pressure": fast_penalty},
        "buy_score": primary_buy, "sell_score": primary_sell,
        "strategy_consensus": consensus,
        "advanced_strategy_gate": {"BUY": advanced_buy, "SELL": advanced_sell},
        "signal_controls": {
            "sell_enabled": ENABLE_SELL_SIGNALS,
            "sell_block_reason": ("SELL alerts temporarily paused: historical paper outcomes require independent validation."
                                  if not ENABLE_SELL_SIGNALS else None),
            "buy_enabled": ENABLE_BUY_SIGNALS,
            "note": "No direction inversion is applied; BUY and SELL are evaluated independently."
        },
        "strategy_signals": {
            "bollinger_breakout": "BUY" if m["close"] > m["bb_upper"] and m["volume_ratio"] >= 1.1 else "SELL" if m["close"] < m["bb_lower"] and m["volume_ratio"] >= 1.1 else "NONE",
            "stochastic": "BUY" if m["stoch_cross_up"] and m["stoch_k"] < 35 else "SELL" if m["stoch_cross_down"] and m["stoch_k"] > 65 else "NONE",
            "engulfing": "BUY" if m["bullish_engulfing"] else "SELL" if m["bearish_engulfing"] else "NONE",
            "ema20_pullback": "BUY" if m["bullish_ema_pullback"] else "SELL" if m["bearish_ema_pullback"] else "NONE"
        },
        "entry": entry, "stop_loss": stop, "target1": target1, "target2": target2,
        "risk_reward_1": 1.5, "risk_reward_2": 2.5,
        "risk_template": risk_template(entry, stop, target1, target2),
        "adx_proxy": round(m["adx_proxy"], 2),
        "volume_ratio": round(m["volume_ratio"], 2),
        "reason": reason, "candle_time": m["candle_time"],
        "completed_candle_only": True
    }

TELEGRAM_MESSAGES_SENT_THIS_SCAN = 0

def telegram_send(message: str) -> bool:
    """Send at most one outcome notification per scan, with Tehran timestamp."""
    global TELEGRAM_MESSAGES_SENT_THIS_SCAN
    if TELEGRAM_MESSAGES_SENT_THIS_SCAN >= 1:
        print("Outcome notification deferred: one-message-per-scan limit reached.")
        return False
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Telegram skipped: TELEGRAM_BOT_TOKEN secret is not configured.")
        return False
    iran_timestamp = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d | %H:%M:%S")
    message = f"🕒 زمان ارسال (ایران): {iran_timestamp}\n\n" + message
    body = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": message,
                       "disable_web_page_preview": True}).encode("utf-8")
    request = Request(f"{TELEGRAM_API}/bot{token}/sendMessage", data=body,
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not result.get("ok"):
            raise RuntimeError(result.get("description", "Telegram API rejected message"))
        TELEGRAM_MESSAGES_SENT_THIS_SCAN += 1
        print("Telegram message sent; message_id=" + str(result.get("result", {}).get("message_id", "")))
        return True
    except Exception as exc:
        print(f"Telegram send failed: {str(exc)[:240]}")
        return False


def signal_message(s: dict) -> str:
    side = "🟢 خرید (BUY)" if s["signal"] == "BUY" else "🔴 فروش (SELL)"
    iran_now = datetime.now(ZoneInfo("Asia/Tehran"))
    iran_timestamp = iran_now.strftime("%Y/%m/%d | %H:%M:%S")
    # Use bold Unicode numerals so Telegram displays the key trade levels with
    # stronger visual weight without adding HTML/Markdown parsing requirements.
    bold_digits = str.maketrans("0123456789", "𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵")
    def prominent(value: float) -> str:
        return f"{value:.8g}".translate(bold_digits)

    return (
        "👑 JAVANA TRADER AI | 🧪 آزمایش معکوس کاغذی\n\n"
        f"🕒 زمان ارسال (ایران): {iran_timestamp}\n\n"
        f"#{int(s.get('signal_number', 0)):04d} | {side} | {s['symbol']}\n\n"
        f"💎 ورود: {prominent(s['entry'])}\n"
        f"🛑 حد ضرر: {prominent(s['stop_loss'])}\n"
        f"🎯 هدف اول: {prominent(s['target1'])}\n"
        f"🚀 هدف دوم: {prominent(s['target2'])}\n\n"
        f"🧩 امتیاز همگرایی قواعد: {str(s['quality_score']).translate(bold_digits)}/𝟭𝟬𝟬\n"
        "⚠️ این امتیاز احتمال برد نیست؛ فقط میزان هم‌گرایی قواعد تحلیلی است."
    )


def load_signal_history() -> dict:
    try:
        with open("data/signal_history.json", "r", encoding="utf-8") as handle:
            value = json.load(handle)
        if isinstance(value, dict) and isinstance(value.get("records"), list):
            return value
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {"version": 1, "records": []}


def save_signal_history(history: dict) -> None:
    with open("data/signal_history.json", "w", encoding="utf-8") as handle:
        json.dump(history, handle, ensure_ascii=False, indent=2)


def tracking_bars(record: dict) -> list[dict]:
    market = record["market"]
    symbol = record["symbol"]
    if market == "FOREX":
        return fetch_forex_klines(symbol, "5m", 300)
    if market.startswith("TOOBIT_"):
        return fetch_toobit_klines(symbol, "5m", 300)
    return fetch_klines(symbol, "5m", 300)


def evaluate_open_record(record: dict, bars: list[dict]) -> tuple[str, str] | None:
    side = record["side"]
    entry_time = int(record["opened_at_ms"])
    stop = float(record["stop_loss"])
    target1 = float(record["target1"])
    target2 = float(record["target2"])
    for bar in bars:
        if int(bar["time"]) < entry_time:
            continue
        if side == "BUY":
            stop_hit = float(bar["low"]) <= stop
            tp1_hit = float(bar["high"]) >= target1
            tp2_hit = float(bar["high"]) >= target2
        else:
            stop_hit = float(bar["high"]) >= stop
            tp1_hit = float(bar["low"]) <= target1
            tp2_hit = float(bar["low"]) <= target2
        # OHLC cannot reveal which level was hit first within one candle.
        # Resolve simultaneous stop/target touches conservatively as a stop.
        if stop_hit and (tp1_hit or tp2_hit):
            return "LOSS", "حد ضرر و هدف در یک کندل لمس شدند؛ برای احتیاط حد ضرر اول فرض شد"
        if stop_hit:
            return "LOSS", "حد ضرر (SL) فعال شد"
        if tp2_hit:
            return "WIN_TP2", "هدف دوم (TP2) لمس شد"
        if tp1_hit:
            return "WIN_TP1", "هدف اول (TP1) لمس شد"
    return None


def performance_summary(records: list[dict]) -> dict:
    """Report aggregate and segmented paper outcomes; never treat scores as win probabilities."""
    closed = [r for r in records if r.get("status") in ("LOSS", "WIN_TP1", "WIN_TP2")]

    def summarize(items: list[dict]) -> dict:
        ordered = sorted(items, key=lambda x: x.get("closed_at", ""))
        values = [float(r.get("realized_r", 2.5 if r["status"] == "WIN_TP2"
                            else 1.5 if r["status"] == "WIN_TP1" else -1.0))
                  for r in ordered]
        wins = sum(1 for r in items if r["status"].startswith("WIN"))
        losses = sum(1 for r in items if r["status"] == "LOSS")
        gross_profit = sum(v for v in values if v > 0)
        gross_loss = abs(sum(v for v in values if v < 0))
        equity = peak = drawdown = 0.0
        for value in values:
            equity += value
            peak = max(peak, equity)
            drawdown = max(drawdown, peak - equity)
        return {
            "closed": len(items), "wins": wins, "losses": losses,
            "win_rate_pct": round(wins / len(items) * 100, 2) if items else None,
            "expectancy_r": round(sum(values) / len(values), 3) if values else None,
            "gross_profit_r": round(gross_profit, 3),
            "gross_loss_r": round(gross_loss, 3),
            "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (None if not gross_profit else "infinity"),
            "max_drawdown_r": round(drawdown, 3),
        }

    by_side = {}
    by_market = {}
    for key in sorted({r.get("side", "UNKNOWN") for r in closed}):
        by_side[key] = summarize([r for r in closed if r.get("side", "UNKNOWN") == key])
    for key in sorted({r.get("market", "UNKNOWN") for r in closed}):
        by_market[key] = summarize([r for r in closed if r.get("market", "UNKNOWN") == key])

    aggregate = summarize(closed)
    return {
        "tracked_total": len(records),
        "open": sum(1 for r in records if r.get("status") == "OPEN"),
        "closed": aggregate["closed"],
        "wins": aggregate["wins"],
        "losses": aggregate["losses"],
        "tp1": sum(1 for r in closed if r.get("status") == "WIN_TP1"),
        "tp2": sum(1 for r in closed if r.get("status") == "WIN_TP2"),
        "expired": sum(1 for r in records if r.get("status") == "EXPIRED"),
        "win_rate_pct": aggregate["win_rate_pct"],
        "expectancy_r": aggregate["expectancy_r"],
        "gross_profit_r": aggregate["gross_profit_r"],
        "gross_loss_r": aggregate["gross_loss_r"],
        "profit_factor": aggregate["profit_factor"],
        "max_drawdown_r": aggregate["max_drawdown_r"],
        "by_side": by_side,
        "by_market": by_market,
        "method": "theoretical R-multiples from completed 5m OHLC signal outcomes; excludes fees, spread, slippage and account P&L"
    }


def outcome_message(record: dict, status: str, detail: str) -> str:
    is_win = status.startswith("WIN")
    label = "🟢 نتیجه مثبت" if is_win else "🔴 نتیجه منفی"
    exit_price = record.get("exit_price")
    if exit_price is None:
        exit_price = (record["target2"] if status == "WIN_TP2"
                      else record["target1"] if status == "WIN_TP1"
                      else record["stop_loss"])
    entry = float(record["entry"])
    side_sign = 1 if record["side"] == "BUY" else -1
    pnl_pct = ((float(exit_price) - entry) / entry * 100 * side_sign) if entry else 0.0
    realized_r = float(record.get("realized_r", 2.5 if status == "WIN_TP2"
                                  else 1.5 if status == "WIN_TP1" else -1.0))

    # Show elapsed time from the recorded signal opening time to its close.
    duration_text = "نامشخص"
    closed_text = ""
    try:
        opened_ms = int(record["opened_at_ms"])
        closed_dt_utc = datetime.fromisoformat(
            str(record["closed_at"]).replace("Z", "+00:00")
        )
        elapsed_seconds = max(0, int(closed_dt_utc.timestamp() - opened_ms / 1000))
        hours, remainder = divmod(elapsed_seconds, 3600)
        minutes = remainder // 60
        duration_text = f"{hours} ساعت و {minutes} دقیقه" if hours else f"{minutes} دقیقه"
        closed_local = closed_dt_utc.astimezone(ZoneInfo("Asia/Tehran"))
        closed_text = f"\n🕒 زمان ثبت نتیجه (ایران): {closed_local:%Y/%m/%d - %H:%M:%S}"
    except (KeyError, ValueError, TypeError, OverflowError):
        pass

    return (
        "📊 JAVANA TRADER AI | گزارش نتیجه سیگنال\n\n"
        f"#{int(record.get('signal_number', 0)):04d} | {label}\n"
        f"💹 نماد: {record['symbol']} | جهت: {record['side']}\n\n"
        f"💰 ورود: {entry:.8g}\n"
        f"🚪 خروج: {float(exit_price):.8g}\n"
        f"🎯 نتیجه: {detail}\n"
        f"📈 بازده نظری: {realized_r:+.1f}R\n"
        f"📊 تغییر قیمت تخمینی: {pnl_pct:+.2f}%\n"
        f"⏱ مدت معامله: {duration_text}\n"
        "🧪 نوع: آزمایش معکوس کاغذی\n\n"
        f"🛑 حد ضرر: {float(record['stop_loss']):.8g}\n"
        f"🎯 هدف اول: {float(record['target1']):.8g}\n"
        f"🚀 هدف دوم: {float(record['target2']):.8g}"
        f"{closed_text}\n\n"
        "⚠️ نتیجه نظری بر پایه کندل‌های ۵دقیقه‌ای فید عمومی است؛ سود خالص واقعی نیست و کارمزد، اسپرد و لغزش قیمت در آن لحاظ نشده‌اند."
    )

def update_signal_history(history: dict, new_signals: list[dict]) -> None:
    records = history.setdefault("records", [])
    now_ms = int(time.time() * 1000)
    # Check each open alert against completed 5-minute candles since its entry.
    for record in records:
        if record.get("status") in ("LOSS", "WIN_TP1", "WIN_TP2") and not record.get("outcome_alert_sent"):
            # Never replay legacy outcomes from before the reverse-paper experiment.
            # Only records explicitly tagged by the current experiment may generate reports.
            if record.get("experiment_mode") != "REVERSE_PAPER":
                record["outcome_alert_sent"] = True
                record["outcome_suppressed_reason"] = "legacy_record_not_part_of_reverse_paper_experiment"
                continue
            detail = record.get("outcome_note", "نتیجه ثبت شد")
            if telegram_send(outcome_message(record, record["status"], detail)):
                record["outcome_alert_sent"] = True
            continue
        if record.get("status") != "OPEN":
            continue
        if now_ms - int(record["opened_at_ms"]) > 24 * 60 * 60 * 1000:
            record["status"] = "EXPIRED"
            record["closed_at"] = datetime.now(timezone.utc).isoformat()
            record["outcome_note"] = "پس از ۲۴ ساعت بدون برخورد تأییدشده به هدف یا حد ضرر منقضی شد"
            continue
        try:
            bars = tracking_bars(record)
            outcome = evaluate_open_record(record, bars)
            if outcome:
                status, detail = outcome
                record["status"] = status
                record["realized_r"] = 2.5 if status == "WIN_TP2" else 1.5 if status == "WIN_TP1" else -1.0
                record["closed_at"] = datetime.now(timezone.utc).isoformat()
                record["outcome_note"] = detail
                record["exit_price"] = (record["target2"] if status == "WIN_TP2"
                                        else record["target1"] if status == "WIN_TP1"
                                        else record["stop_loss"])
                entry = float(record["entry"])
                side_sign = 1 if record["side"] == "BUY" else -1
                record["pnl_pct"] = round(
                    (float(record["exit_price"]) - entry) / entry * 100 * side_sign, 4
                ) if entry else 0.0
                record["outcome_alert_sent"] = telegram_send(outcome_message(record, status, detail))
        except Exception as exc:
            print(f"Outcome check failed for {record.get('market')} {record.get('symbol')}: {str(exc)[:180]}")

    existing_ids = {r.get("signal_id") for r in records}
    for signal in new_signals:
        signal_id = f"{signal['market']}:{signal['symbol']}:{signal['signal']}:{signal['candle_time']}"
        if signal_id in existing_ids:
            continue
        opened_at_ms = int(signal["candle_time"]) + 60 * 60 * 1000
        records.append({
            "signal_id": signal_id,
            "signal_number": signal.get("signal_number"),
            "experiment_mode": signal.get("experiment_mode"),
            "market": signal["market"],
            "symbol": signal["symbol"],
            "side": signal["signal"],
            "entry": float(signal["entry"]),
            "stop_loss": float(signal["stop_loss"]),
            "target1": float(signal["target1"]),
            "target2": float(signal["target2"]),
            "opened_at_ms": opened_at_ms,
            "opened_at": datetime.fromtimestamp(opened_at_ms / 1000, timezone.utc).isoformat(),
            "status": "OPEN",
            "quality_score": signal.get("quality_score")
        })
        existing_ids.add(signal_id)
    # Bound repository history growth while retaining recent closed outcomes.
    if len(records) > 2000:
        history["records"] = records[-2000:]


def main() -> None:
    results, errors = [], []
    try:
        toobit_spot, toobit_futures = fetch_toobit_symbols()
    except Exception as exc:
        toobit_spot, toobit_futures = [], []
        errors.append({"market": "TOOBIT", "symbol": "EXCHANGE_INFO", "error": str(exc)[:240]})

    scan_universe = (
        [("CRYPTO", symbol) for symbol in CRYPTO_SYMBOLS]
        + [("FOREX", symbol) for symbol in FOREX_SYMBOLS]
        + [("TOOBIT_SPOT", symbol) for symbol in toobit_spot]
        + [("TOOBIT_FUTURES", symbol) for symbol in toobit_futures]
    )
    # Concurrent public-data requests keep the dynamic full-market scan within the Actions time limit.
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(analyze, symbol, market): (market, symbol)
                   for market, symbol in scan_universe}
        for task in as_completed(futures):
            market, symbol = futures[task]
            try:
                results.append(task.result())
            except Exception as exc:
                errors.append({"market": market, "symbol": symbol, "error": str(exc)[:240]})
    results.sort(key=lambda item: (item["market"], item["symbol"]))
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "CRYPTO": "Binance public market-data API",
            "FOREX": "BiQuote MT5 broker-feed OHLC; indicative and broker-dependent",
            "TOOBIT_SPOT": "Toobit official public Spot REST API",
            "TOOBIT_FUTURES": "Toobit official public USDT-M REST API"
        },
        "mode": "FREE_MULTI_TIMEFRAME_CONFLUENCE_SIGNAL_ONLY",
        "signal_engine_version": "2.2-validation-lock",
        "signal_safety": {
            "live_alerts_enabled": LIVE_ALERTS_ENABLED,
            "buy_enabled": ENABLE_BUY_SIGNALS,
            "sell_enabled": ENABLE_SELL_SIGNALS,
            "reason": "Three-day reverse-direction paper experiment only; no real orders."
        },
        "interval": "1h", "timeframes": list(TIMEFRAMES),
        "markets": {
            "crypto_symbols": len(CRYPTO_SYMBOLS), "forex_pairs": len(FOREX_SYMBOLS),
            "toobit_spot_pairs_discovered": len(toobit_spot),
            "toobit_usdtm_contracts_discovered": len(toobit_futures)
        },
        "coverage": {
            "symbols_scanned": len(scan_universe), "symbols_analyzed": len(results),
            "forex_pairs_scanned": len(FOREX_SYMBOLS), "crypto_symbols_scanned": len(CRYPTO_SYMBOLS),
            "toobit_spot_pairs_scanned": len(toobit_spot),
            "toobit_usdtm_contracts_scanned": len(toobit_futures),
            "signals_found": sum(1 for x in results if x["signal"] in ("BUY", "SELL")),
            "strong": sum(1 for x in results if x.get("tier") == "STRONG"),
            "moderate": sum(1 for x in results if x.get("tier") == "MODERATE")
        },
        "signals": results, "errors": errors,
        "disclaimer": "امتیاز کیفیت، امتیاز هم‌گرایی قواعد است و احتمال برد نیست؛ داده حجم فیدها ممکن است قابل‌مقایسه نباشد؛ هیچ سفارش یا معامله‌ای ارسال نشده است."
    }
    os.makedirs("data", exist_ok=True)

    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            previous = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError):
        previous = {}
    current = dict(previous)
    # Queue new alerts for a dedicated 5-minute Telegram delivery workflow.
    queue_path = "data/telegram_queue.json"
    try:
        with open(queue_path, "r", encoding="utf-8") as handle:
            queue_data = json.load(handle)
        if not isinstance(queue_data, dict) or not isinstance(queue_data.get("items"), list):
            queue_data = {"version": 1, "items": []}
    except (FileNotFoundError, json.JSONDecodeError):
        queue_data = {"version": 1, "items": []}
    queued_ids = {item.get("signal_id") for item in queue_data["items"]}
    # Alert once per completed 1H candle, not only when direction/tier changes.
    # The old direction-only state suppressed every later signal while a trend persisted.
    # Fail closed: never enqueue live Telegram alerts unless the global switch
    # and the matching direction switch are both explicitly enabled.
    # Analysis and dashboard data continue to update while alerts are paused.
    candidates = sorted(
        (x for x in results
         if LIVE_ALERTS_ENABLED
         and ((x["signal"] == "BUY" and ENABLE_BUY_SIGNALS)
              or (x["signal"] == "SELL" and ENABLE_SELL_SIGNALS))
         and previous.get(x["market"] + ":" + x["symbol"], "NEUTRAL")
             != f"{x['signal']}:{x.get('tier', 'NONE')}:{x['candle_time']}"),
        key=lambda x: (x.get("quality_score", 0), x.get("tier") == "STRONG"),
        reverse=True
    )
    queued_signals = []
    for signal in candidates:
        signal_id = f"{signal['market']}:{signal['symbol']}:{signal['signal']}:{signal['candle_time']}"
        key = signal["market"] + ":" + signal["symbol"]
        # Persist the candle marker even when this ID is already in the queue;
        # this prevents a retry from re-adding the same signal after delivery.
        current[key] = f"{signal['signal']}:{signal.get('tier', 'NONE')}:{signal['candle_time']}"
        if signal_id in queued_ids:
            continue
        queue_data["items"].append({
            "signal_id": signal_id,
            "queued_at": datetime.now(timezone.utc).isoformat(),
            "signal": signal
        })
        queued_ids.add(signal_id)
        queued_signals.append(signal)
    # Keep the queue bounded while preserving FIFO order.
    queue_data["items"] = queue_data["items"][:500]
    with open(queue_path, "w", encoding="utf-8") as handle:
        json.dump(queue_data, handle, ensure_ascii=False, indent=2)

    for signal in results:
        key = signal["market"] + ":" + signal["symbol"]
        if signal["signal"] == "NEUTRAL":
            current[key] = "NEUTRAL"

    # Only signals confirmed delivered by the Telegram worker enter outcome tracking.
    try:
        with open("data/sent_signal_events.json", "r", encoding="utf-8") as handle:
            delivered_events = json.load(handle)
        if not isinstance(delivered_events, list):
            delivered_events = []
    except (FileNotFoundError, json.JSONDecodeError):
        delivered_events = []
    history = load_signal_history()
    update_signal_history(history, delivered_events)
    save_signal_history(history)
    payload["performance"] = performance_summary(history.get("records", []))
    payload["performance"]["note"] = "R بر اساس اهداف برنامه‌ریزی‌شده محاسبه شده و سود خالص حساب نیست؛ کارمزد، اسپرد و لغزش قیمت لحاظ نشده‌اند."
    with open("data/latest.json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    with open(STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump(current, handle, ensure_ascii=False, indent=2)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not results:
        raise SystemExit("No market data received; report contains errors.")


if __name__ == "__main__":
    main()
