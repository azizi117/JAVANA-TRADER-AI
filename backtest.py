#!/usr/bin/env python3
"""Conservative OHLC backtest for the baseline EMA/RSI/MACD strategy.

Signals use completed candles only; entries occur at the next candle open.
If SL and TP are both touched in one candle, SL is assumed first.
Costs are explicit inputs. This is a research simulator, not a broker fill model.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def indicators(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    close = x.close.astype(float)
    x["ema20"] = close.ewm(span=20, adjust=False).mean()
    x["ema50"] = close.ewm(span=50, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    x["rsi"] = 100 - 100 / (1 + rs)
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    x["macd_hist"] = macd - macd.ewm(span=9, adjust=False).mean()
    prev = close.shift(1)
    tr = pd.concat([(x.high - x.low), (x.high - prev).abs(),
                    (x.low - prev).abs()], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    return x


def run_backtest(raw: pd.DataFrame, starting_cash: float = 10_000,
                 risk_pct: float = 0.25, spread_bps: float = 1.0,
                 slippage_bps: float = 1.0, commission_bps: float = 0.5):
    required = {"open", "high", "low", "close"}
    if not required.issubset(raw.columns):
        raise ValueError(f"CSV must contain {sorted(required)}")
    if len(raw) < 100:
        raise ValueError("At least 100 candles are required.")
    if not 0 < risk_pct <= 1:
        raise ValueError("risk_pct must be in (0, 1].")
    d = indicators(raw.reset_index(drop=True))
    cash = float(starting_cash)
    peak = cash
    max_dd = 0.0
    position = None
    trades = []
    equity_curve = []

    # Each iteration processes the bar that follows the signal bar.
    for i in range(60, len(d)):
        bar = d.iloc[i]
        signal_bar = d.iloc[i - 1]
        exit_reason = None
        if position:
            side = position["side"]
            stop_hit = bar.low <= position["sl"] if side == 1 else bar.high >= position["sl"]
            target_hit = bar.high >= position["tp"] if side == 1 else bar.low <= position["tp"]
            if stop_hit:  # pessimistic ordering when both levels are crossed
                raw_exit, exit_reason = position["sl"], "SL"
            elif target_hit:
                raw_exit, exit_reason = position["tp"], "TP"
            if exit_reason:
                exit_px = raw_exit * (1 - slippage_bps / 10000 * side)
                gross = side * (exit_px - position["entry"]) * position["units"]
                fees = (position["entry"] + exit_px) * position["units"] * commission_bps / 10000
                net = gross - fees
                cash += net
                trades.append({"side": "BUY" if side == 1 else "SELL",
                               "entry": position["entry"], "exit": exit_px,
                               "reason": exit_reason, "net_pnl": net,
                               "r_multiple": net / position["risk_cash"] if position["risk_cash"] else 0})
                position = None

        if position is None:
            vals = [signal_bar.ema20, signal_bar.ema50, signal_bar.rsi,
                    signal_bar.macd_hist, signal_bar.atr]
            if not any(pd.isna(v) for v in vals) and signal_bar.atr > 0:
                prev = d.iloc[i - 2]
                side = 1 if (prev.ema20 <= prev.ema50 and signal_bar.ema20 > signal_bar.ema50
                             and signal_bar.rsi >= 52 and signal_bar.macd_hist > 0) else (
                       -1 if (prev.ema20 >= prev.ema50 and signal_bar.ema20 < signal_bar.ema50
                              and signal_bar.rsi <= 48 and signal_bar.macd_hist < 0) else 0)
                if side:
                    raw_entry = float(bar.open)
                    entry = raw_entry * (1 + (spread_bps / 2 + slippage_bps) / 10000 * side)
                    distance = 1.5 * float(signal_bar.atr)
                    sl = entry - side * distance
                    tp = entry + side * 2 * distance
                    risk_cash = cash * risk_pct / 100
                    units = risk_cash / distance
                    if units > 0 and np.isfinite(units):
                        position = {"side": side, "entry": entry, "sl": sl,
                                    "tp": tp, "units": units, "risk_cash": risk_cash}
        peak = max(peak, cash)
        max_dd = max(max_dd, (peak - cash) / peak if peak else 0)
        equity_curve.append(cash)

    if position:
        last = float(d.iloc[-1].close)
        side = position["side"]
        exit_px = last * (1 - slippage_bps / 10000 * side)
        gross = side * (exit_px - position["entry"]) * position["units"]
        fees = (position["entry"] + exit_px) * position["units"] * commission_bps / 10000
        net = gross - fees
        cash += net
        trades.append({"side": "BUY" if side == 1 else "SELL", "entry": position["entry"],
                       "exit": exit_px, "reason": "END", "net_pnl": net,
                       "r_multiple": net / position["risk_cash"] if position["risk_cash"] else 0})

    t = pd.DataFrame(trades)
    wins = int((t.net_pnl > 0).sum()) if not t.empty else 0
    losses = int((t.net_pnl <= 0).sum()) if not t.empty else 0
    gross_profit = float(t.loc[t.net_pnl > 0, "net_pnl"].sum()) if not t.empty else 0.0
    gross_loss = float(-t.loc[t.net_pnl < 0, "net_pnl"].sum()) if not t.empty else 0.0
    result = {
        "starting_cash": starting_cash, "ending_cash": round(cash, 2),
        "net_return_pct": round((cash / starting_cash - 1) * 100, 3),
        "trades": len(t), "wins": wins, "losses": losses,
        "win_rate_pct": round(wins / len(t) * 100, 2) if len(t) else 0,
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else None,
        "max_drawdown_pct": round(max_dd * 100, 3),
        "avg_r": round(float(t.r_multiple.mean()), 3) if len(t) else None,
        "cost_assumptions_bps": {"spread": spread_bps, "slippage_per_side": slippage_bps,
                                 "commission_per_side": commission_bps},
        "warning": "Historical simulation only. Not evidence of future profitability."
    }
    return result, t


def main():
    p = argparse.ArgumentParser(description="JAVANA conservative OHLC backtest")
    p.add_argument("--csv", required=True)
    p.add_argument("--cash", type=float, default=10000)
    p.add_argument("--risk-pct", type=float, default=0.25)
    p.add_argument("--spread-bps", type=float, default=1.0)
    p.add_argument("--slippage-bps", type=float, default=1.0)
    p.add_argument("--commission-bps", type=float, default=0.5)
    p.add_argument("--out", default="reports/backtest")
    a = p.parse_args()
    raw = pd.read_csv(a.csv)
    report, trades = run_backtest(raw, a.cash, a.risk_pct, a.spread_bps,
                                  a.slippage_bps, a.commission_bps)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    trades.to_csv(out.with_suffix(".csv"), index=False)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
