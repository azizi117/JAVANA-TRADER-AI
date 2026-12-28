#!/usr/bin/env python3
"""Export historical candles from the currently logged-in MT5 terminal to CSV."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

TIMEFRAMES = {
    "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1,
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--bars", type=int, default=30000)
    parser.add_argument("--output-dir", default="data")
    args = parser.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    timeframe_name = cfg["timeframe"]
    if timeframe_name not in TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe_name}")
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for symbol in cfg["symbols"]:
            if not mt5.symbol_select(symbol, True):
                print(f"Skip {symbol}: symbol unavailable")
                continue
            rates = mt5.copy_rates_from_pos(symbol, TIMEFRAMES[timeframe_name], 0, args.bars)
            if rates is None or len(rates) == 0:
                print(f"Skip {symbol}: no history returned ({mt5.last_error()})")
                continue
            frame = pd.DataFrame(rates)
            frame["time"] = pd.to_datetime(frame["time"], unit="s", utc=True)
            path = out_dir / f"{symbol}_{timeframe_name}.csv"
            frame.to_csv(path, index=False)
            print(f"Exported {len(frame)} candles: {path}")
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
