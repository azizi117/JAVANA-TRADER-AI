#!/usr/bin/env python3
"""JAVANA forward-direction paper analysis. Read-only public market data; never places orders."""
from __future__ import annotations
import json, math, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://api.toobit.com"
OUT = Path("data/analysis.json")
HISTORY = Path("data/signals.json")
TIMEFRAMES = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000}
REQUEST_DELAY_SECONDS = 0.12
MAX_HISTORY = 1000

def get_json(path, params=None):
    query = urllib.parse.urlencode(params or {})
    url = BASE + path + (("?" + query) if query else "")
    req = urllib.request.Request(url, headers={"Accept":"application/json","User-Agent":"JAVANA-SMART-TRADING/1.0"})
    last = None
    for attempt in range(5):
        try:
            time.sleep(REQUEST_DELAY_SECONDS)
            with urllib.request.urlopen(req, timeout=25) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            last = exc
            if attempt < 4:
                time.sleep(min(2 ** attempt, 12))
    raise RuntimeError(f"Toobit request failed: {url}: {last}")

def ema(values, period):
    if len(values) < period: raise ValueError("insufficient EMA candles")
    value = sum(values[:period]) / period
    alpha = 2 / (period + 1)
    for item in values[period:]: value = item * alpha + value * (1-alpha)
    return value

def rsi(values, period=14):
    if len(values) <= period: raise ValueError("insufficient RSI candles")
    changes = [b-a for a,b in zip(values[-period-1:-1], values[-period:])]
    gain = sum(max(x,0) for x in changes) / period
    loss = sum(max(-x,0) for x in changes) / period
    if loss == 0: return 100.0 if gain else 50.0
    return 100 - 100/(1 + gain/loss)

def atr(candles, period=14):
    if len(candles) <= period: raise ValueError("insufficient ATR candles")
    ranges=[]
    for prev, cur in zip(candles[-period-1:-1], candles[-period:]):
        ranges.append(max(cur["high"]-cur["low"], abs(cur["high"]-prev["close"]), abs(cur["low"]-prev["close"])))
    return sum(ranges)/period

def parse_mark(rows):
    if isinstance(rows, dict): rows = rows.get("data", rows.get("result", []))
    out=[]
    for x in rows or []:
        try:
            out.append({"time":int(x.get("time",x.get("t",0))),
                "open":float(x.get("open",x.get("o"))),"high":float(x.get("high",x.get("h"))),
                "low":float(x.get("low",x.get("l"))),"close":float(x.get("close",x.get("c")))})
        except (TypeError,ValueError): continue
    return sorted(out,key=lambda x:x["time"])

def parse_spot(rows):
    rows = rows.get("data",[]) if isinstance(rows,dict) else rows
    out=[]
    for x in rows or []:
        try: out.append((int(x[0]),float(x[5])))
        except (TypeError,ValueError,IndexError): continue
    return dict(out)

def candles_for(symbol, index_symbol, tf, now_ms):
    duration=TIMEFRAMES[tf]
    mark=parse_mark(get_json("/quote/v1/markPrice/klines",{"symbol":symbol,"interval":tf,"from":now_ms-duration*110,"to":now_ms,"limit":110}))
    spot=parse_spot(get_json("/quote/v1/klines",{"symbol":index_symbol,"interval":tf,"startTime":now_ms-duration*110,"endTime":now_ms,"limit":110}))
    for c in mark: c["volume"]=spot.get(c["time"],0.0)
    # Discard the currently-forming candle. All indicators use closed candles only.
    if mark and now_ms < mark[-1]["time"] + duration: mark=mark[:-1]
    return mark

def build_levels(side, entry, atr_value):
    if side not in ('BUY','SELL') or entry <= 0 or atr_value <= 0:
        raise ValueError('invalid side, entry or ATR')
    risk=1.5*atr_value
    if side=='BUY': return {'sl':entry-risk,'tp1':entry+1.5*risk,'tp2':entry+2.5*risk,'risk':risk}
    return {'sl':entry+risk,'tp1':entry-1.5*risk,'tp2':entry-2.5*risk,'risk':risk}

def analyze(symbol, entry, c5, c15, c1h):
    if min(len(c5),len(c15),len(c1h)) < 60: return None
    close5=[x["close"] for x in c5]
    e20,e50=ema(close5,20),ema(close5,50)
    r=rsi(close5)
    a=atr(c5)
    avg_vol=sum(x["volume"] for x in c5[-21:-1])/20
    vol_ratio=(c5[-1]["volume"]/avg_vol) if avg_vol>0 else 0
    up5=e20>e50
    up15=ema([x["close"] for x in c15],20)>ema([x["close"] for x in c15],50)
    up1h=ema([x["close"] for x in c1h],20)>ema([x["close"] for x in c1h],50)
    # Forward mapping only: bullish alignment => BUY; bearish alignment => SELL.
    if up5 and up15 and up1h and 52 <= r <= 68 and vol_ratio >= 1.15:
        side="BUY"
    elif not up5 and not up15 and not up1h and 32 <= r <= 48 and vol_ratio >= 1.15:
        side="SELL"
    else:
        return None
    if not math.isfinite(a) or a<=0 or entry<=0: return None
    levels=build_levels(side,entry,a)
    return {"symbol":symbol,"side":side,"entry":entry,"sl":levels["sl"],"tp1":levels["tp1"],"tp2":levels["tp2"],
        "risk":levels["risk"],"rsi14":round(r,2),"volume_ratio":round(vol_ratio,2),
        "ema20":e20,"ema50":e50,"atr14":a,"timeframe":"5m",
        "confirmations":["EMA20/50 aligned on 5m, 15m and 1h","RSI14 in directional band","closed-candle volume >= 1.15x 20-candle average"],
        "candle_time":c5[-1]["time"],"created_at":datetime.now(timezone.utc).isoformat(),
        "status":"PAPER_OPEN","mode":"FORWARD_PAPER"}

def eligible_contracts(info):
    rows = info.get("contracts", []) if isinstance(info, dict) else []
    return [item for item in rows
        if item.get("status") == "TRADING"
        and item.get("quoteAsset") == "USDT"
        and item.get("inverse") is False
        and item.get("index")]

def read_json(path, default):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError: return default

def main():
    now_ms=int(time.time()*1000)
    info=get_json("/api/v1/exchangeInfo")
    contracts=eligible_contracts(info)
    tickers=get_json("/quote/v1/contract/ticker/24hr")
    ticker_map={x.get("s"):x for x in tickers if isinstance(x,dict)}
    ranked=[]
    for c in contracts:
        try: qv=float(ticker_map.get(c["symbol"],{}).get("qv",0) or 0)
        except (TypeError,ValueError): qv=0
        ranked.append((qv,c))
    ranked.sort(key=lambda x:x[0],reverse=True)
    # No volume threshold and no symbol cap: attempt every eligible active USDT contract.
    old=read_json(HISTORY,{"signals":[]})
    history=old.get("signals",[]) if isinstance(old,dict) else []
    seen={x.get("key") for x in history}
    new=[]
    errors=[]
    analyzed=0
    no_signal=0
    skipped=0
    for _,contract in ranked:
        symbol=contract["symbol"]
        try:
            index_symbol=contract["index"]
            cs={tf:candles_for(symbol,index_symbol,tf,now_ms) for tf in TIMEFRAMES}
            ticker=ticker_map.get(symbol,{})
            mark=get_json("/quote/v1/markPrice",{"symbol":symbol})
            entry=float(mark.get("price")) if isinstance(mark,dict) and mark.get("price") is not None else float(ticker.get("c"))
            candidate=analyze(symbol,entry,cs["5m"],cs["15m"],cs["1h"])
            analyzed += 1
            if not candidate:
                no_signal += 1
                continue
            key=f'{symbol}:{candidate["candle_time"]}:{candidate["side"]}'
            if key in seen: continue
            candidate["key"]=key
            history.append(candidate); seen.add(key); new.append(candidate)
        except Exception as exc:
            skipped += 1
            errors.append({"symbol":symbol,"error":str(exc)[:240]})
    history=history[-MAX_HISTORY:]
    top_markets=[]
    for qv, contract in ranked[:100]:
        ticker=ticker_map.get(contract["symbol"],{})
        try:
            top_markets.append({"symbol":contract["symbol"],"price":float(ticker.get("c")),
                "change_24h":float(ticker.get("P",0) or 0),"quote_volume":qv})
        except (TypeError,ValueError): pass
    payload={"schema":1,"mode":"FORWARD_PAPER","source":"Toobit public USDT-M futures market data",
        "updated_at":datetime.now(timezone.utc).isoformat(),"symbols_available":len(contracts),
        "symbols_scanned":len(ranked),"symbols_analyzed":analyzed,"symbols_no_signal":no_signal,
        "symbols_failed":skipped,"signals_generated":len(new),"errors":errors,"signals":new,"markets":top_markets,
        "status":"OK" if not errors else ("PARTIAL" if analyzed else "ERROR")}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    HISTORY.write_text(json.dumps({"schema":1,"mode":"FORWARD_PAPER","signals":history},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"available":len(contracts),"scanned":len(ranked),"analyzed":analyzed,
        "no_signal":no_signal,"failed":skipped,"new_signals":len(new),"status":payload["status"]}))

if __name__=="__main__": main()
