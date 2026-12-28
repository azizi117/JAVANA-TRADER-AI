"""Feature and inference layer for JAVANA TRADER AI."""
from __future__ import annotations

from pathlib import Path
import joblib
import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "ret_1", "ret_3", "ret_8", "range_pct", "body_pct",
    "ema_gap", "rsi", "macd_norm", "atr_pct",
    "volatility_10", "volume_change"
]


def build_features(rates: pd.DataFrame) -> pd.DataFrame:
    df = rates.copy()
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    open_ = df["open"].astype(float)
    volume_col = "tick_volume" if "tick_volume" in df.columns else None

    df["ret_1"] = close.pct_change(1)
    df["ret_3"] = close.pct_change(3)
    df["ret_8"] = close.pct_change(8)
    df["range_pct"] = (high - low) / close.replace(0, np.nan)
    df["body_pct"] = (close - open_) / close.replace(0, np.nan)

    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    df["ema_gap"] = (ema20 - ema50) / close.replace(0, np.nan)

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df["rsi"] = (100 - (100 / (1 + rs))) / 100

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    df["macd_norm"] = (macd - macd_signal) / close.replace(0, np.nan)

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(),
                    (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    df["atr_pct"] = atr / close.replace(0, np.nan)
    df["volatility_10"] = df["ret_1"].rolling(10).std()
    if volume_col:
        vol = df[volume_col].astype(float)
        df["volume_change"] = vol.pct_change().replace([np.inf, -np.inf], np.nan)
    else:
        df["volume_change"] = 0.0
    return df


def load_model(path: str | Path):
    model_path = Path(path)
    if not model_path.is_file():
        return None
    return joblib.load(model_path)


def predict_latest(rates: pd.DataFrame, model) -> dict | None:
    features = build_features(rates)
    row = features[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).dropna()
    if row.empty:
        return None
    probabilities = model.predict_proba(row.iloc[[-1]])[0]
    classes = list(model.classes_)
    best_idx = int(np.argmax(probabilities))
    label = int(classes[best_idx])
    return {
        "label": label,
        "confidence": float(probabilities[best_idx]),
        "probabilities": {str(int(c)): float(p) for c, p in zip(classes, probabilities)}
    }
