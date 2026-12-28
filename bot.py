#!/usr/bin/env python3
"""JAVANA Trader: conservative MT5 signal/paper-trading prototype.

Orders are disabled by default. If enabled, execution is permitted only when
MT5 explicitly reports a DEMO account (trade_mode == 0).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import time
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

from ai_engine import load_model, predict_latest
from strategy_engine import analyze_market
from openai_brain import decide_market

TIMEFRAMES = {
    "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1,
}


def load_config(path: Path) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    required = ("symbols", "timeframe", "risk_per_trade_pct",
                "daily_loss_limit_pct", "max_open_positions")
    missing = [key for key in required if key not in cfg]
    if missing:
        raise ValueError(f"Missing config keys: {', '.join(missing)}")
    if cfg["timeframe"] not in TIMEFRAMES:
        raise ValueError("Unsupported timeframe. Use M1, M5, M15, M30, H1, H4 or D1.")
    if not 0 < float(cfg["risk_per_trade_pct"]) <= 1:
        raise ValueError("risk_per_trade_pct must be greater than 0 and at most 1.")
    if not 0 < float(cfg["daily_loss_limit_pct"]) <= 5:
        raise ValueError("daily_loss_limit_pct must be greater than 0 and at most 5.")
    return cfg


def indicators(rates) -> pd.DataFrame:
    df = pd.DataFrame(rates)
    df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    delta = df["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    df["rsi"] = 100 - (100 / (1 + rs))
    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    df["macd_hist"] = macd - macd.ewm(span=9, adjust=False).mean()
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs()
    ], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return df


def get_signal(df: pd.DataFrame):
    if len(df) < 60:
        return None
    prev, cur = df.iloc[-3], df.iloc[-2]
    values = [cur.ema20, cur.ema50, cur.rsi, cur.macd_hist, cur.atr]
    if any(pd.isna(v) for v in values) or cur.atr <= 0:
        return None
    crossed_up = prev.ema20 <= prev.ema50 and cur.ema20 > cur.ema50
    crossed_down = prev.ema20 >= prev.ema50 and cur.ema20 < cur.ema50
    if crossed_up and cur.rsi >= 52 and cur.macd_hist > 0:
        return "BUY", float(cur.close), float(cur.atr)
    if crossed_down and cur.rsi <= 48 and cur.macd_hist < 0:
        return "SELL", float(cur.close), float(cur.atr)
    return None


def volume_for_risk(symbol: str, side: str, entry: float, sl: float,
                    equity: float, risk_pct: float, max_volume: float) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        return 0.0
    order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
    one_lot_loss = mt5.order_calc_profit(order_type, symbol, 1.0, entry, sl)
    if one_lot_loss is None or one_lot_loss == 0:
        return 0.0
    risk_cash = equity * (risk_pct / 100.0)
    raw = min(risk_cash / abs(one_lot_loss), max_volume, info.volume_max)
    step = info.volume_step or 0.01
    volume = math.floor(raw / step) * step
    if volume < info.volume_min:
        return 0.0
    return round(volume, 8)


def daily_loss_exceeded(start_equity: float, current_equity: float, limit_pct: float) -> bool:
    if start_equity <= 0:
        return True
    return current_equity <= start_equity * (1 - limit_pct / 100.0)


def submit_demo_order(symbol: str, side: str, volume: float,
                      sl: float, tp: float, cfg: dict) -> bool:
    tick = mt5.symbol_info_tick(symbol)
    info = mt5.symbol_info(symbol)
    if tick is None or info is None:
        logging.error("%s: no current tick/symbol metadata; order skipped", symbol)
        return False
    price = tick.ask if side == "BUY" else tick.bid
    order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "price": price,
        "sl": round(sl, info.digits),
        "tp": round(tp, info.digits),
        "deviation": int(cfg.get("deviation_points", 20)),
        "magic": int(cfg.get("magic", 28122026)),
        "comment": "JAVANA demo prototype",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_FOK,
    }
    result = mt5.order_send(request)
    if result is None:
        logging.error("%s: order_send failed: %s", symbol, mt5.last_error())
        return False
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        logging.error("%s: broker rejected order retcode=%s comment=%s",
                      symbol, result.retcode, result.comment)
        return False
    logging.info("%s: DEMO order accepted ticket=%s", symbol, result.order)
    return True


def run(cfg: dict):
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        account = mt5.account_info()
        if account is None:
            raise RuntimeError("No MT5 account session. Open MT5 and log into a demo account.")
        if cfg.get("enable_demo_orders", False) and account.trade_mode != 0:
            raise RuntimeError("Safety stop: order execution is allowed only on MT5 DEMO accounts.")
        logging.info("Connected to MT5 server=%s login=%s equity=%.2f mode=%s",
                     account.server, account.login, account.equity, account.trade_mode)
        if account.trade_mode != 0:
            logging.warning("Connected account is not marked DEMO. Signal-only mode enforced.")
        demo_orders = bool(cfg.get("enable_demo_orders", False) and account.trade_mode == 0)
        ai_cfg = cfg.get("ai", {})
        ai_enabled = bool(ai_cfg.get("enabled", True))
        ai_models = {}
        if ai_enabled:
            model_template = ai_cfg.get("model_path_template", "models/{symbol}_{timeframe}.joblib")
            for configured_symbol in cfg["symbols"]:
                model_path = model_template.format(symbol=configured_symbol, timeframe=cfg["timeframe"])
                ai_models[configured_symbol] = load_model(model_path)
                if ai_models[configured_symbol] is None:
                    logging.warning("%s: AI model missing at %s; this symbol will be skipped",
                                    configured_symbol, model_path)
                else:
                    logging.info("%s: symbol-specific AI model loaded", configured_symbol)
        start_equity = float(account.equity)
        timeframe = TIMEFRAMES[cfg["timeframe"]]
        last_candle = {}
        from datetime import datetime, timezone
        trade_day = datetime.now(timezone.utc).date()
        trades_today = 0
        last_trade_epoch = 0.0
        max_trades_per_day = max(1, int(cfg.get("max_trades_per_day", 8)))
        daily_trade_target = max(1, int(cfg.get("daily_trade_target", 6)))
        min_trade_interval = max(0, int(cfg.get("min_seconds_between_trades", 900)))
        logging.info("Daily trade target=%s; hard cap=%s (target is not a forced minimum)",
                     daily_trade_target, max_trades_per_day)

        while True:
            account = mt5.account_info()
            if account is None:
                logging.error("Lost account info; stopping.")
                break
            current_day = datetime.now(timezone.utc).date()
            if current_day != trade_day:
                trade_day = current_day
                start_equity = float(account.equity)
                trades_today = 0
                last_trade_epoch = 0.0
                logging.info("New UTC trading day; daily counters reset.")
            if daily_loss_exceeded(start_equity, float(account.equity),
                                   float(cfg["daily_loss_limit_pct"])):
                logging.critical("Daily equity-loss limit reached; stopping the bot.")
                break
            positions = mt5.positions_get()
            if positions is None:
                positions = ()
            bot_positions = [p for p in positions if p.magic == int(cfg.get("magic", 28122026))]
            for symbol in cfg["symbols"]:
                if not mt5.symbol_select(symbol, True):
                    logging.warning("%s: symbol unavailable in this broker; check exact Market Watch name", symbol)
                    continue
                rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, int(cfg.get("bars", 300)))
                if rates is None or len(rates) < 60:
                    logging.warning("%s: insufficient candle data", symbol)
                    continue
                df = indicators(rates)
                candle_time = int(df.iloc[-2].time)
                if last_candle.get(symbol) == candle_time:
                    continue
                last_candle[symbol] = candle_time
                ai_prediction = None
                if ai_enabled:
                    ai_model = ai_models.get(symbol)
                    if ai_model is not None:
                        prediction = predict_latest(pd.DataFrame(rates[:-1]), ai_model)  # exclude MT5's still-forming candle
                        if prediction is not None:
                            ai_prediction = prediction
                        else:
                            logging.info("%s: AI features unavailable; technical strategies remain active", symbol)
                    else:
                        logging.info("%s: no trained ML model; using rule-based strategy ensemble", symbol)

                if trades_today >= max_trades_per_day:
                    logging.info("Daily trade safety cap reached (%s); no more entries today.", max_trades_per_day)
                    continue
                if time.time() - last_trade_epoch < min_trade_interval:
                    continue

                strategy_cfg = cfg.get("strategies", {})
                analysis = analyze_market(
                    df,
                    ai_prediction=ai_prediction,
                    min_score=float(strategy_cfg.get("min_score", 4.0)),
                    min_edge=float(strategy_cfg.get("min_edge", 1.5)),
                )
                gpt_cfg = cfg.get("gpt_brain", {})
                if gpt_cfg.get("enabled", True):
                    decision = decide_market(
                        symbol, cfg["timeframe"], df.iloc[:-1],
                        technical_context=analysis,
                        ml_prediction=ai_prediction,
                        model=str(gpt_cfg.get("model", "gpt-6.2-sol")),
                    )
                    side = decision["action"]
                    logging.info("%s: GPT PRIMARY %s confidence=%.2f | %s | flags=%s",
                                 symbol, side, decision["confidence"],
                                 decision["rationale"], decision["risk_flags"])
                    if side not in {"BUY", "SELL"} or decision["confidence"] < float(gpt_cfg.get("min_confidence", 0.70)):
                        continue
                else:
                    if analysis is None or analysis["side"] == "NEUTRAL":
                        continue
                    side = analysis["side"]
                atr = float(analysis["atr"] if analysis is not None else df.iloc[-2].atr)
                logging.info(
                    "%s: CONSENSUS %s | buy=%.2f sell=%.2f edge=%.2f RSI=%.1f strategies=%s",
                    symbol, side, analysis["buy_score"], analysis["sell_score"],
                    analysis["edge"], analysis["rsi"],
                    json.dumps(analysis["strategies"], ensure_ascii=False),
                )
                info = mt5.symbol_info(symbol)
                tick = mt5.symbol_info_tick(symbol)
                if info is None or tick is None:
                    continue
                spread_points = (tick.ask - tick.bid) / info.point
                if spread_points > float(cfg.get("max_spread_points", 80)):
                    logging.info("%s: %s filtered; spread %.1f points too high",
                                 symbol, side, spread_points)
                    continue
                if any(p.symbol == symbol for p in bot_positions):
                    logging.info("%s: existing bot position; duplicate signal ignored", symbol)
                    continue
                if len(bot_positions) >= int(cfg["max_open_positions"]):
                    logging.info("Max open positions reached; signal ignored for %s", symbol)
                    continue
                distance = 1.5 * atr
                entry = tick.ask if side == "BUY" else tick.bid
                sl = entry - distance if side == "BUY" else entry + distance
                tp = entry + 2 * distance if side == "BUY" else entry - 2 * distance
                volume = volume_for_risk(symbol, side, entry, sl, float(account.equity),
                                         float(cfg["risk_per_trade_pct"]),
                                         float(cfg.get("max_volume", 0.10)))
                if volume <= 0:
                    logging.warning("%s: calculated volume below broker minimum; signal not traded", symbol)
                    continue
                logging.info("SIGNAL %s %s | entry=%.*f SL=%.*f TP=%.*f volume=%s RSI=%.1f",
                             symbol, side, info.digits, entry, info.digits, sl,
                             info.digits, tp, volume, float(df.iloc[-2].rsi))
                if demo_orders:
                    if submit_demo_order(symbol, side, volume, sl, tp, cfg):
                        trades_today += 1
                        last_trade_epoch = time.time()
                        logging.info("Daily trades: %s/%s (target %s; hard cap %s)",
                                     trades_today, max_trades_per_day, daily_trade_target, max_trades_per_day)
                        refreshed = mt5.positions_get()
                        bot_positions = [p for p in (refreshed or ())
                                         if p.magic == int(cfg.get("magic", 28122026))]
                else:
                    logging.info("PAPER MODE: no order sent.")
            time.sleep(max(1, int(cfg.get("poll_seconds", 5))))
    finally:
        mt5.shutdown()


def main():
    parser = argparse.ArgumentParser(description="JAVANA MT5 demo trader prototype")
    parser.add_argument("--config", default="config.json", help="Path to JSON configuration")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level),
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(Path(args.config))
    run(cfg)


if __name__ == "__main__":
    main()
