#!/usr/bin/env python3
"""JAVANA TRADER AI — transparent reverse-signal paper scanner. No order placement."""
from __future__ import annotations
import json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
BASE="https://api.toobit.com"; STATE_PATH=Path("data/state.json"); TEHRAN=ZoneInfo("Asia/Tehran")
TIMEFRAMES={"5m":300_000,"15m":900_000,"1h":3_600_000}
MAX_SYMBOLS=int(os.getenv("MAX_SYMBOLS","15")); MIN_QUOTE_VOLUME=float(os.getenv("MIN_24H_QUOTE_VOLUME","1000000"))
RISK_ATR=1.5; TP_R=(1.5,2.5)

def http_json(url,payload=None,attempts=3):
    body=None if payload is None else json.dumps(payload).encode()
    headers={"User-Agent":"JAVANA-TRADER-AI/3.0"}
    if body is not None: headers["Content-Type"]="application/json"
    last_error=None
    for attempt in range(attempts):
        try:
            req=urllib.request.Request(url,data=body,headers=headers)
            with urllib.request.urlopen(req,timeout=12) as response: return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            last_error=exc
            if attempt+1<attempts: time.sleep(1.5*(attempt+1))
    raise RuntimeError(f"HTTP request failed after {attempts} attempts: {url}: {last_error}")

def get_json(path,params=None):
    query=urllib.parse.urlencode(params or {})
    return http_json(f"{BASE}{path}"+(f"?{query}" if query else ""))

def ema(values,period):
    if len(values)<period: raise ValueError("not enough candles for EMA")
    alpha=2/(period+1); result=sum(values[:period])/period
    for value in values[period:]: result=value*alpha+result*(1-alpha)
    return result

def rsi(values,period=14):
    if len(values)<=period: raise ValueError("not enough candles for RSI")
    gains=[]; losses=[]
    for before,after in zip(values[-period-1:-1],values[-period:]):
        change=after-before; gains.append(max(change,0.0)); losses.append(max(-change,0.0))
    avg_gain=sum(gains)/period; avg_loss=sum(losses)/period
    if avg_loss==0: return 100.0 if avg_gain else 50.0
    return 100-100/(1+avg_gain/avg_loss)

def atr(candles,period=14):
    if len(candles)<=period: raise ValueError("not enough candles for ATR")
    trs=[]
    for prev,cur in zip(candles[-period-1:-1],candles[-period:]):
        trs.append(max(cur["high"]-cur["low"],abs(cur["high"]-prev["close"]),abs(cur["low"]-prev["close"])))
    return sum(trs)/period

def parse_spot_klines(rows):
    candles=[{"time":int(r[0]),"open":float(r[1]),"high":float(r[2]),"low":float(r[3]),
              "close":float(r[4]),"volume":float(r[5])} for r in rows]
    return sorted(candles,key=lambda c:c["time"])

def parse_mark_klines(data):
    rows=data.get("data",data) if isinstance(data,dict) else data
    candles=[{"time":int(r.get("time",r.get("t",0))),
              "open":float(r["open"] if "open" in r else r["o"]),
              "high":float(r["high"] if "high" in r else r["h"]),
              "low":float(r["low"] if "low" in r else r["l"]),
              "close":float(r["close"] if "close" in r else r["c"]),"volume":0.0} for r in rows]
    return sorted(candles,key=lambda c:c["time"])

def reverse_side(original_side):
    if original_side not in ("BUY","SELL"): raise ValueError("side must be BUY or SELL")
    return "SELL" if original_side=="BUY" else "BUY"

def reversed_levels(entry,original_side,atr_value):
    side=reverse_side(original_side); risk=atr_value*RISK_ATR
    if risk<=0 or entry<=0: raise ValueError("entry and ATR must be positive")
    if side=="BUY": return {"side":side,"sl":entry-risk,"tp1":entry+risk*TP_R[0],"tp2":entry+risk*TP_R[1],"risk":risk}
    return {"side":side,"sl":entry+risk,"tp1":entry-risk*TP_R[0],"tp2":entry-risk*TP_R[1],"risk":risk}

def evaluate_candidate(c5,c15,c1h,entry,symbol):
    c5,c15,c1h=c5[:-1],c15[:-1],c1h[:-1]  # drop in-progress candles
    if min(len(c5),len(c15),len(c1h))<60: return None
    closes=[c["close"] for c in c5]; fast,slow=ema(closes,20),ema(closes,50)
    strength=rsi(closes); volatility=atr(c5); vols=[c["volume"] for c in c5[-21:-1]]
    volume_avg=sum(vols)/len(vols) if vols else 0
    volume_ratio=c5[-1]["volume"]/volume_avg if volume_avg else 0
    trend15=ema([c["close"] for c in c15],20)>ema([c["close"] for c in c15],50)
    trend1h=ema([c["close"] for c in c1h],20)>ema([c["close"] for c in c1h],50)
    trend5=fast>slow
    if trend5 and 52<=strength<=68 and volume_ratio>=1.15 and trend15 and trend1h: original="BUY"
    elif (not trend5) and 32<=strength<=48 and volume_ratio>=1.15 and (not trend15) and (not trend1h): original="SELL"
    else: return None
    levels=reversed_levels(entry,original,volatility)
    return {"symbol":symbol,"original_side":original,"side":levels["side"],"entry":entry,"sl":levels["sl"],
            "tp1":levels["tp1"],"tp2":levels["tp2"],"risk":levels["risk"],"atr":volatility,"rsi":strength,
            "ema20":fast,"ema50":slow,"volume_ratio":volume_ratio,
            "confirmations":["5m EMA20/50","15m EMA20/50","1h EMA20/50","RSI14","volume >= 1.15x"],
            "candle_time":c5[-1]["time"],"status":"OPEN","created_at":datetime.now(timezone.utc).isoformat()}

def load_state():
    if not STATE_PATH.exists(): return {"schema":1,"signals":[],"last_scan":None}
    try:
        state=json.loads(STATE_PATH.read_text())
        if not isinstance(state.get("signals"),list): raise ValueError("invalid signals list")
        return state
    except Exception as exc: raise RuntimeError(f"State file unreadable; refusing to overwrite: {exc}")

def save_state(state):
    STATE_PATH.parent.mkdir(parents=True,exist_ok=True); temp=STATE_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n"); temp.replace(STATE_PATH)

def telegram_send(message):
    token=(os.environ.get("JAVANA_NEW_BOT_TOKEN","").strip() or os.environ.get("TELEGRAM_BOT_TOKEN","").strip()); chat_id=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat_id: raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID GitHub secret")
    result=http_json(f"https://api.telegram.org/bot{token}/sendMessage",{"chat_id":chat_id,"text":message,"disable_web_page_preview":True})
    if not result.get("ok"): raise RuntimeError(f"Telegram rejected message: {result}")

def format_signal(s):
    now=datetime.now(TEHRAN).strftime("%Y/%m/%d %H:%M:%S")
    return ("🧪 JAVANA TRADER AI | سیگنال معکوس آزمایشی\n"+f"📍 {s['symbol']}\n"
            f"🔁 جهت اصلی: {s['original_side']} ← جهت آزمایشی: {s['side']}\n"
            f"💰 ورود مرجع: {s['entry']:.8g}\n🛑 حدضرر: {s['sl']:.8g}\n"
            f"🎯 هدف ۱: {s['tp1']:.8g} | هدف ۲: {s['tp2']:.8g}\n"
            f"📊 RSI: {s['rsi']:.1f} | حجم: {s['volume_ratio']:.2f}x\n"
            "✅ تأیید: EMA20/50 در 5m + 15m + 1h\n"+f"🕒 زمان ایران: {now}\n"
            "⚠️ فقط شبیه‌سازی؛ بدون سفارش واقعی و بدون تضمین سود.")

def main():
    if not (os.getenv("JAVANA_NEW_BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")) or not os.getenv("TELEGRAM_CHAT_ID"):
        raise RuntimeError("Set JAVANA_NEW_BOT_TOKEN (preferred) or TELEGRAM_BOT_TOKEN, plus TELEGRAM_CHAT_ID, in GitHub Actions secrets.")
    state=load_state(); info=get_json("/api/v1/exchangeInfo")
    contracts=[c for c in info.get("contracts",[]) if c.get("status")=="TRADING" and c.get("quoteAsset")=="USDT"
               and c.get("inverse") is False and c.get("index")]
    tickers=get_json("/quote/v1/contract/ticker/24hr"); ticker_map={t.get("s"):t for t in tickers}
    ranked=[]
    for contract in contracts:
        qv=float(ticker_map.get(contract.get("symbol"),{}).get("qv",0) or 0)
        if qv>=MIN_QUOTE_VOLUME: ranked.append((qv,contract))
    ranked.sort(key=lambda x:x[0],reverse=True); selected=ranked[:MAX_SYMBOLS]; now_ms=int(time.time()*1000)
    created=0; errors=0
    for _,contract in selected:
        symbol,index_symbol=contract["symbol"],contract["index"]
        try:
            candles_by_tf={}
            for tf,duration in TIMEFRAMES.items():
                mark_raw=get_json("/quote/v1/markPrice/klines",{"symbol":symbol,"interval":tf,
                    "from":now_ms-duration*100,"to":now_ms,"limit":100})
                mark=parse_mark_klines(mark_raw)
                spot=parse_spot_klines(get_json("/quote/v1/klines",{"symbol":index_symbol,"interval":tf,"startTime":now_ms-duration*100,"endTime":now_ms,"limit":100}))
                volumes={c["time"]:c["volume"] for c in spot}
                for candle in mark: candle["volume"]=volumes.get(candle["time"],0.0)
                candles_by_tf[tf]=mark
            latest=get_json("/quote/v1/markPrice",{"symbol":symbol})
            signal=evaluate_candidate(candles_by_tf["5m"],candles_by_tf["15m"],candles_by_tf["1h"],float(latest["price"]),symbol)
            if not signal: continue
            key=f"{symbol}:{signal['candle_time']}:{signal['side']}"
            if any(s.get("key")==key for s in state["signals"]): continue
            signal["key"]=key; telegram_send(format_signal(signal)); state["signals"].append(signal); created+=1
        except Exception as exc:
            errors+=1; print(f"ERROR {symbol}: {exc}",file=sys.stderr)
    state["last_scan"]=datetime.now(timezone.utc).isoformat(); state["signals"]=state["signals"][-1000:]; save_state(state)
    print(f"Scan complete: symbols={len(selected)} new_signals={created} errors={errors}")
    if errors and not selected: raise RuntimeError("No contracts could be scanned")

if __name__=="__main__": main()
