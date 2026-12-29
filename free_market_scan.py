#!/usr/bin/env python3
"""Free scheduled crypto market scanner. Signals only; never places orders."""
import json, math, os, time
from datetime import datetime, timezone
from urllib.request import Request, urlopen

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
BASE = "https://api.binance.com/api/v3/klines"
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_CHAT_ID = "@JavanaTraderSignal"
STATE_PATH = "data/telegram_state.json"

def fetch_klines(symbol, interval="1h", limit=180):
    url = f"{BASE}?symbol={symbol}&interval={interval}&limit={limit}"
    req = Request(url, headers={"User-Agent": "JAVANA-TRADER-AI-free-scanner/1.0"})
    with urlopen(req, timeout=20) as response:
        raw = json.loads(response.read().decode("utf-8"))
    return [{"time": int(x[0]), "open": float(x[1]), "high": float(x[2]),
             "low": float(x[3]), "close": float(x[4]), "volume": float(x[5])}
            for x in raw]

def ema(values, period):
    alpha = 2.0 / (period + 1)
    out = [values[0]]
    for value in values[1:]:
        out.append(alpha * value + (1 - alpha) * out[-1])
    return out

def analyze(symbol):
    bars = fetch_klines(symbol)
    closes = [x["close"] for x in bars]
    e20, e50 = ema(closes, 20), ema(closes, 50)
    gains, losses = [], []
    for i in range(1, len(closes)):
        change = closes[i] - closes[i-1]
        gains.append(max(change, 0.0)); losses.append(max(-change, 0.0))
    avg_gain = sum(gains[-14:]) / 14
    avg_loss = sum(losses[-14:]) / 14
    rsi = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    macd_line = [a-b for a,b in zip(ema(closes,12), ema(closes,26))]
    signal_line = ema(macd_line,9)
    macd_hist = macd_line[-1] - signal_line[-1]
    recent = bars[-15:]
    trs = []
    for i in range(-14, 0):
        b, prev = bars[i], bars[i-1]["close"]
        trs.append(max(b["high"]-b["low"], abs(b["high"]-prev), abs(b["low"]-prev)))
    atr = sum(trs)/len(trs)
    trend_up = e20[-1] > e50[-1]
    trend_down = e20[-1] < e50[-1]
    if trend_up and rsi >= 52 and macd_hist > 0:
        action, reason = "BUY", "EMA20 بالای EMA50؛ RSI و MACD همسو"
    elif trend_down and rsi <= 48 and macd_hist < 0:
        action, reason = "SELL", "EMA20 پایین EMA50؛ RSI و MACD همسو"
    else:
        action, reason = "NEUTRAL", "شرایط روند و مومنتوم هم‌جهت نیست؛ ورود انجام نشود"
    # Conservative confidence is a heuristic score, not a probability.
    strength = min(1.0, abs(rsi-50)/25 + abs(macd_hist)/(atr or 1)*0.25)
    confidence = round(min(0.85, 0.50 + strength*0.25), 3) if action != "NEUTRAL" else 0.0
    return {"symbol": symbol, "interval": "1h", "price": closes[-1],
            "change_24h_pct": round((closes[-1]/closes[-25]-1)*100, 3),
            "ema20": round(e20[-1], 6), "ema50": round(e50[-1], 6),
            "rsi14": round(rsi, 2), "macd_hist": macd_hist,
            "atr14": atr, "signal": action, "heuristic_confidence": confidence,
            "reason": reason, "candle_time": bars[-1]["time"]}

def telegram_send(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Telegram skipped: TELEGRAM_BOT_TOKEN secret is not configured.")
        return False
    body = json.dumps({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "disable_web_page_preview": True
    }).encode("utf-8")
    req = Request(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not result.get("ok"):
            raise RuntimeError(result.get("description", "Telegram API rejected message"))
        print("Telegram message sent.")
        return True
    except Exception as exc:
        print(f"Telegram send failed: {str(exc)[:240]}")
        return False

def signal_message(signal):
    side = "🟢 خرید (BUY)" if signal["signal"] == "BUY" else "🔴 فروش (SELL)"
    price = signal["price"]
    atr = signal["atr14"]
    if signal["signal"] == "BUY":
        stop, target1, target2 = price - 1.5 * atr, price + 2 * atr, price + 3 * atr
    else:
        stop, target1, target2 = price + 1.5 * atr, price - 2 * atr, price - 3 * atr
    return (
        f"📊 JAVANA TRADER AI | سیگنال جدید\\n\\n"
        f"💹 نماد: {signal['symbol']}\\n"
        f"⏱ تایم‌فریم: 1 ساعت\\n"
        f"📍 جهت: {side}\\n"
        f"💰 قیمت مرجع: {price:.8g}\\n"
        f"🛑 حد ضرر تخمینی: {stop:.8g}\\n"
        f"🎯 هدف اول: {target1:.8g}\\n"
        f"🎯 هدف دوم: {target2:.8g}\\n"
        f"📈 RSI: {signal['rsi14']}\\n"
        f"🧠 امتیاز اطمینان الگوریتمی: {signal['heuristic_confidence']} (احتمال برد نیست)\\n"
        f"🔎 دلیل: {signal['reason']}\\n\\n"
        f"⚠️ تحلیل آزمایشی است؛ قیمت مرجع و سطوح تخمینی‌اند. این پیام توصیه مالی یا دستور معامله نیست."
    )

def main():
    results, errors = [], []
    for symbol in SYMBOLS:
        try:
            results.append(analyze(symbol))
        except Exception as exc:
            errors.append({"symbol": symbol, "error": str(exc)[:240]})
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Binance public market-data API",
        "mode": "FREE_CRYPTO_SCAN_SIGNAL_ONLY",
        "interval": "1h",
        "signals": results,
        "errors": errors,
        "disclaimer": "تحلیل الگوریتمی آزمایشی است؛ confidence احتمال برد نیست؛ هیچ سفارش یا معامله‌ای ارسال نشده است."
    }
    os.makedirs("data", exist_ok=True)
    with open("data/latest.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    # Send only when a symbol's direction changes to BUY/SELL. Persist state to avoid repeats.
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            previous = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        previous = {}
    current = dict(previous)
    for signal in results:
        symbol, direction = signal["symbol"], signal["signal"]
        old_direction = previous.get(symbol, "NEUTRAL")
        if direction in ("BUY", "SELL") and direction != old_direction:
            if telegram_send(signal_message(signal)):
                current[symbol] = direction
        elif direction == "NEUTRAL":
            current[symbol] = "NEUTRAL"
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not results:
        raise SystemExit("No market data received; report contains errors.")

if __name__ == "__main__":
    main()
