#!/usr/bin/env python3
"""Train one real ML model per symbol from MT5-exported CSV files."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Train JAVANA AI models for every configured MT5 symbol.")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--model-dir", default="models")
    parser.add_argument("--horizon", type=int, default=8)
    parser.add_argument("--atr-threshold", type=float, default=0.8)
    args = parser.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    timeframe = cfg["timeframe"]
    data_dir, model_dir = Path(args.data_dir), Path(args.model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    successes, failures = [], []

    for symbol in cfg["symbols"]:
        source = data_dir / f"{symbol}_{timeframe}.csv"
        output = model_dir / f"{symbol}_{timeframe}.joblib"
        if not source.is_file():
            failures.append((symbol, "historical CSV not found"))
            print(f"SKIP {symbol}: missing {source}")
            continue
        command = [
            sys.executable, "train_ai.py", "--csv", str(source),
            "--output", str(output), "--horizon", str(args.horizon),
            "--atr-threshold", str(args.atr_threshold),
        ]
        print(f"\n=== Training {symbol} {timeframe} ===", flush=True)
        result = subprocess.run(command, check=False)
        if result.returncode == 0 and output.is_file():
            successes.append(symbol)
        else:
            failures.append((symbol, f"trainer exit code {result.returncode}"))

    print("\nTraining summary")
    print("Models created:", ", ".join(successes) if successes else "none")
    for symbol, reason in failures:
        print(f"Not trained: {symbol} — {reason}")
    return 0 if successes else 1


if __name__ == "__main__":
    raise SystemExit(main())
