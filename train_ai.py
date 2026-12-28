#!/usr/bin/env python3
"""Train a time-ordered baseline classifier from MT5 candle CSV data.

CSV must contain: time, open, high, low, close; tick_volume is recommended.
The model predicts whether the close H bars ahead moves beyond +/- ATR threshold.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import balanced_accuracy_score, classification_report
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from ai_engine import FEATURE_COLUMNS, build_features


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", required=True, help="Historical MT5 candle CSV")
    parser.add_argument("--output", default="models/market_model.joblib")
    parser.add_argument("--horizon", type=int, default=8, help="Bars ahead for target")
    parser.add_argument("--atr-threshold", type=float, default=0.8)
    args = parser.parse_args()

    raw = pd.read_csv(args.csv)
    if "time" in raw.columns:
        raw = raw.sort_values("time").drop_duplicates("time", keep="last").reset_index(drop=True)
    # MT5 exports include the currently forming candle as the final row.
    if len(raw) > 0:
        raw = raw.iloc[:-1].copy()
    required = {"open", "high", "low", "close"}
    missing = required - set(raw.columns)
    if missing:
        raise ValueError(f"CSV missing columns: {sorted(missing)}")
    if args.horizon < 1:
        raise ValueError("--horizon must be at least 1")

    features = build_features(raw)
    close = raw["close"].astype(float)
    future_return = (close.shift(-args.horizon) - close) / close
    atr_fraction = features["atr_pct"]
    scaled_move = future_return / atr_fraction.replace(0, np.nan)
    target = pd.Series(0, index=raw.index, dtype="int64")
    target[scaled_move > args.atr_threshold] = 1
    target[scaled_move < -args.atr_threshold] = -1

    dataset = features[FEATURE_COLUMNS].copy()
    dataset["target"] = target
    dataset = dataset.replace([np.inf, -np.inf], np.nan).dropna()
    if len(dataset) < 500:
        raise ValueError(f"Need at least 500 usable rows; got {len(dataset)}")
    # Remove the final horizon rows, whose future labels do not exist.
    dataset = dataset.iloc[:-args.horizon]
    split = int(len(dataset) * 0.8)
    # Purge the final horizon-labelled rows from training so their future
    # outcome window cannot overlap the first test observations.
    train_end = max(1, split - args.horizon)
    train, test = dataset.iloc[:train_end], dataset.iloc[split:]
    if test.empty:
        raise ValueError("Not enough rows left for a holdout after the horizon purge.")
    if train["target"].nunique() < 2:
        raise ValueError("Training period has fewer than two target classes; collect more varied data.")

    model = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("classifier", HistGradientBoostingClassifier(
            max_iter=180, learning_rate=0.06, max_leaf_nodes=15,
            l2_regularization=1.0, random_state=42
        ))
    ])
    model.fit(train[FEATURE_COLUMNS], train["target"])
    predictions = model.predict(test[FEATURE_COLUMNS])
    print("Chronological holdout balanced accuracy:",
          round(balanced_accuracy_score(test["target"], predictions), 4))
    print(classification_report(test["target"], predictions, zero_division=0))
    print("Holdout rows:", len(test), "| Train rows:", len(train))
    print("NOTE: Holdout metrics are historical diagnostics, not evidence of future profitability.")

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, output)
    metadata = {
        "features": FEATURE_COLUMNS, "horizon_bars": args.horizon,
        "atr_threshold": args.atr_threshold, "train_rows": len(train),
        "test_rows": len(test), "warning": "Research model; not proof of profitability."
    }
    output.with_suffix(".json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print("Saved model:", output)


if __name__ == "__main__":
    main()
