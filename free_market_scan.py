#!/usr/bin/env python3
"""Professional multi-timeframe crypto scanner. Analysis/signals only; never places orders."""
from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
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
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_CHAT_ID = "@JavanaTraderSignal"
STATE_PATH = "data/telegram_state.json"
MIN_SCORE = 5
MIN_EDGE = 2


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



def fetch_forex_klines(symbol: str, interval: str, limit: int = 240) -> list[dict]:
    """Indicative FX candles from Yahoo's public chart endpoint, not broker quotes."""
    source_interval = {"1h": "60m", "4h": "60m"}.get(interval, interval)
    period = {"5m": "5d", "15m": "1mo", "60m": "3mo"}[source_interval]
    query = urlencode({"interval": source_interval, "range": period})
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?{query}"
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; JAVANA-TRADER-AI/1.0)",
                                    "Accept": "application/json"})
    last_error = None
    for attempt in range(2):
        try:
            with urlopen(request, timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
            result = payload.get("chart", {}).get("result") or []
            if not result:
                raise RuntimeError(str(payload.get("chart", {}).get("error") or "No chart data"))
            chart = result[0]
            stamps = chart.get("timestamp") or []
            quote = (chart.get("indicators", {}).get("quote") or [{}])[0]
            bars = []
            for i, stamp in enumerate(stamps):
                values = [quote.get(key, [None] * len(stamps))[i] for key in ("open", "high", "low", "close")]
                if any(value is None for value in values):
                    continue
                duration = 3600 if source_interval == "60m" else (300 if source_interval == "5m" else 900)
                volumes = quote.get("volume") or [0] * len(stamps)
                bars.append({"time": int(stamp) * 1000, "open_time": int(stamp) * 1000,
                             "close_time": (int(stamp) + duration) * 1000,
                             "open": float(values[0]), "high": float(values[1]),
                             "low": float(values[2]), "close": float(values[3]),
                             "volume": float(volumes[i] or 0)})
            now_ms = int(time.time() * 1000)
            bars = [bar for bar in bars if bar["close_time"] <= now_ms]
            if interval == "4h":
                grouped = {}
                for bar in bars:
                    bucket = (bar["time"] // 14_400_000) * 14_400_000
                    grouped.setdefault(bucket, []).append(bar)
                bars = []
                for bucket, group in sorted(grouped.items()):
                    if len(group) < 4:
                        continue
                    bars.append({"time": bucket, "open_time": bucket, "close_time": bucket + 14_400_000,
                                 "open": group[0]["open"], "high": max(x["high"] for x in group),
                                 "low": min(x["low"] for x in group), "close": group[-1]["close"],
                                 "volume": sum(x["volume"] for x in group)})
            if len(bars) < 100:
                raise RuntimeError(f"Insufficient completed Yahoo FX candles: {len(bars)}")
            return bars[-limit:]
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError, IndexError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1.0)
    raise RuntimeError(f"{symbol} {interval}: {last_error}")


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
    return {
        "price": close, "close_24h_ago": closes[-25], "ema20": e20[-1], "ema50": e50[-1], "ema200": e200[-1],
        "rsi": rsi, "macd_hist": macd_hist, "atr": atr, "atr_pct": atr / close * 100,
        "adx_proxy": dx, "plus_di": plus_di, "minus_di": minus_di,
        "volume_ratio": volume_ratio, "candle_time": bars[-1]["time"],
        "previous_high": max(highs[-21:-1]), "previous_low": min(lows[-21:-1]),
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
    return buy, sell, buy_reasons, sell_reasons


def analyze(symbol: str, market: str = "CRYPTO") -> dict:
    fetcher = fetch_forex_klines if market == "FOREX" else fetch_klines
    frames = {tf: indicators(fetcher(symbol, tf)) for tf in TIMEFRAMES}
    votes = {tf: score_timeframe(frames[tf]) for tf in TIMEFRAMES}
    primary_buy, primary_sell, buy_reasons, sell_reasons = votes["1h"]
    higher_buy, higher_sell, _, _ = votes["4h"]
    middle_buy, middle_sell, _, _ = votes["15m"]
    fast_buy, fast_sell, _, _ = votes["5m"]

    side, tier = "NEUTRAL", "NONE"
    reason = "تأیید کافی وجود ندارد؛ از ورود صرف‌نظر شود"
    buy_edge = primary_buy - primary_sell
    sell_edge = primary_sell - primary_buy
    if (primary_buy >= 5 and buy_edge >= 2 and higher_buy > higher_sell
            and middle_buy >= middle_sell):
        side, tier = "BUY", "STRONG"
        reason = " | ".join(buy_reasons[:5]) + "؛ روند ۴ساعته و ۱۵دقیقه تأیید می‌کنند"
    elif (primary_sell >= 5 and sell_edge >= 2 and higher_sell > higher_buy
            and middle_sell >= middle_buy):
        side, tier = "SELL", "STRONG"
        reason = " | ".join(sell_reasons[:5]) + "؛ روند ۴ساعته و ۱۵دقیقه تأیید می‌کنند"
    elif (primary_buy >= 4 and buy_edge >= 1 and middle_buy > middle_sell
            and not (higher_sell - higher_buy >= 2) and fast_sell - fast_buy < 3):
        side, tier = "BUY", "MODERATE"
        reason = " | ".join(buy_reasons[:4]) + "؛ فرصت متوسط، تأیید روند بلندمدت کامل نیست"
    elif (primary_sell >= 4 and sell_edge >= 1 and middle_sell > middle_buy
            and not (higher_buy - higher_sell >= 2) and fast_buy - fast_sell < 3):
        side, tier = "SELL", "MODERATE"
        reason = " | ".join(sell_reasons[:4]) + "؛ فرصت متوسط، تأیید روند بلندمدت کامل نیست"

    m = frames["1h"]
    entry = m["price"]
    stop_distance = max(1.5 * m["atr"], entry * 0.002)
    stop = entry - stop_distance if side == "BUY" else entry + stop_distance
    target1 = entry + (1.5 * stop_distance if side == "BUY" else -1.5 * stop_distance)
    target2 = entry + (2.5 * stop_distance if side == "BUY" else -2.5 * stop_distance)
    raw_score = max(primary_buy, primary_sell)
    quality = min(100, round(raw_score / 8 * 100))
    if side == "NEUTRAL":
        quality = 0
    elif tier == "MODERATE":
        quality = min(74, quality)
    return {
        "symbol": symbol, "market": market, "interval": "1h", "timeframes": frames,
        "price": entry, "change_24h_pct": round((entry / m["close_24h_ago"] - 1) * 100, 3),
        "ema20": round(m["ema20"], 8), "ema50": round(m["ema50"], 8),
        "rsi14": round(m["rsi"], 2), "macd_hist": m["macd_hist"],
        "atr14": m["atr"], "signal": side, "tier": tier,
        "quality_score": quality, "heuristic_confidence": quality / 100,
        "buy_score": primary_buy, "sell_score": primary_sell,
        "entry": entry, "stop_loss": stop, "target1": target1, "target2": target2,
        "risk_reward_1": 1.5, "risk_reward_2": 2.5,
        "adx_proxy": round(m["adx_proxy"], 2),
        "volume_ratio": round(m["volume_ratio"], 2),
        "reason": reason, "candle_time": m["candle_time"],
        "completed_candle_only": True
    }

def telegram_send(message: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Telegram skipped: TELEGRAM_BOT_TOKEN secret is not configured.")
        return False
    body = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": message,
                       "disable_web_page_preview": True}).encode("utf-8")
    request = Request(f"{TELEGRAM_API}/bot{token}/sendMessage", data=body,
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not result.get("ok"):
            raise RuntimeError(result.get("description", "Telegram API rejected message"))
        print("Telegram message sent; message_id=" + str(result.get("result", {}).get("message_id", "")))
        return True
    except Exception as exc:
        print(f"Telegram send failed: {str(exc)[:240]}")
        return False


def signal_message(s: dict) -> str:
    side = "🟢 خرید (BUY)" if s["signal"] == "BUY" else "🔴 فروش (SELL)"
    market_name = "فارکس" if s.get("market") == "FOREX" else "رمزارز"
    tier_name = "قوی" if s.get("tier") == "STRONG" else "متوسط"
    return (
        "📊 JAVANA TRADER AI | تحلیل چندتایم‌فریمی\\n"
        f"بازار: {market_name}\\n\\n"
        f"💹 نماد: {s['symbol']}\\n⏱ تایم‌فریم اصلی: 1H | تأیید: 15M + 4H\\n"
        f"📍 جهت: {side} | سطح: {tier_name}\\n💰 قیمت مرجع: {s['entry']:.8g}\\n"
        f"🛑 حد ضرر تخمینی: {s['stop_loss']:.8g}\\n"
        f"🎯 هدف ۱ (1.5R): {s['target1']:.8g}\\n🎯 هدف ۲ (2.5R): {s['target2']:.8g}\\n"
        f"📈 RSI: {s['rsi14']} | ADX proxy: {s['adx_proxy']}\\n"
        f"📊 نسبت حجم به میانگین: {s['volume_ratio']}x\\n"
        f"🧠 امتیاز کیفیت الگوریتم: {s['quality_score']}/100 (احتمال برد نیست)\\n"
        f"🔎 دلایل: {s['reason']}\\n\\n"
        "⚠️ داده فارکس Yahoo ممکن است تأخیری و شاخصی باشد؛ قیمت bid/ask کارگزار و اسپرد لحاظ نشده است. "
        "تحلیل آزمایشی است و هیچ سفارشی ارسال نشده است."
    )


def main() -> None:
    results, errors = [], []
    scan_universe = [("CRYPTO", symbol) for symbol in CRYPTO_SYMBOLS] + [("FOREX", symbol) for symbol in FOREX_SYMBOLS]
    for market, symbol in scan_universe:
        try:
            results.append(analyze(symbol, market))
        except Exception as exc:
            errors.append({"market": market, "symbol": symbol, "error": str(exc)[:240]})
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {"CRYPTO": "Binance public market-data API", "FOREX": "Yahoo Finance public chart data; indicative and may be delayed"},
        "mode": "FREE_MULTI_TIMEFRAME_SIGNAL_ONLY",
        "interval": "1h", "timeframes": list(TIMEFRAMES),
        "markets": {"crypto_symbols": len(CRYPTO_SYMBOLS), "forex_pairs": len(FOREX_SYMBOLS)},
        "coverage": {"symbols_scanned": len(CRYPTO_SYMBOLS) + len(FOREX_SYMBOLS), "forex_pairs_scanned": len(FOREX_SYMBOLS), "crypto_symbols_scanned": len(CRYPTO_SYMBOLS), "signals_found": sum(1 for x in results if x["signal"] in ("BUY", "SELL")),
                     "strong": sum(1 for x in results if x.get("tier") == "STRONG"),
                     "moderate": sum(1 for x in results if x.get("tier") == "MODERATE")},
        "signals": results, "errors": errors,
        "disclaimer": "تحلیل الگوریتمی چندتایم‌فریمی است؛ امتیاز کیفیت احتمال برد نیست؛ هیچ سفارش یا معامله‌ای ارسال نشده است."
    }
    os.makedirs("data", exist_ok=True)
    with open("data/latest.json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)

    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            previous = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError):
        previous = {}
    current = dict(previous)
    for signal in results:
        symbol, direction = signal["market"] + ":" + signal["symbol"], signal["signal"] + ":" + signal.get("tier", "NONE")
        old_direction = previous.get(symbol, "NEUTRAL")
        if direction.startswith(("BUY:", "SELL:")) and direction != old_direction:
            if telegram_send(signal_message(signal)):
                current[symbol] = direction
        elif direction == "NEUTRAL":
            current[symbol] = "NEUTRAL"
    with open(STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump(current, handle, ensure_ascii=False, indent=2)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not results:
        raise SystemExit("No market data received; report contains errors.")


if __name__ == "__main__":
    main()
