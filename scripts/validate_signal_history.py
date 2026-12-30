#!/usr/bin/env python3
"""Read-only validation report for JAVANA paper-signal history.

This tool never enables alerts and never treats paper OHLC outcomes as live P&L.
"""
from __future__ import annotations

import json
from pathlib import Path

HISTORY = Path("data/signal_history.json")
OUTPUT = Path("data/validation_report.json")
COST_STRESS_R = 0.10
MIN_SAMPLE_PER_SIDE = 100
MIN_NET_EXPECTANCY_R = 0.10
MIN_PROFIT_FACTOR = 1.20


def realized_r(record: dict) -> float:
    if "realized_r" in record:
        return float(record["realized_r"])
    return {"LOSS": -1.0, "WIN_TP1": 1.5, "WIN_TP2": 2.5}[record["status"]]


def summarize(records: list[dict]) -> dict:
    ordered = sorted(records, key=lambda x: str(x.get("closed_at", "")))
    values = [realized_r(item) for item in ordered]
    wins = sum(value > 0 for value in values)
    losses = sum(value < 0 for value in values)
    gross_profit = sum(value for value in values if value > 0)
    gross_loss = -sum(value for value in values if value < 0)
    equity = peak = max_drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    expectancy = sum(values) / len(values) if values else None
    net_expectancy = expectancy - COST_STRESS_R if expectancy is not None else None
    profit_factor = gross_profit / gross_loss if gross_loss else (None if not gross_profit else "infinity")
    return {
        "closed": len(values),
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round(wins / len(values) * 100, 2) if values else None,
        "gross_expectancy_r": round(expectancy, 4) if expectancy is not None else None,
        "estimated_cost_stress_r_per_trade": COST_STRESS_R,
        "net_expectancy_after_cost_stress_r": round(net_expectancy, 4) if net_expectancy is not None else None,
        "profit_factor_before_costs": round(profit_factor, 4) if isinstance(profit_factor, (int, float)) else profit_factor,
        "max_drawdown_r": round(max_drawdown, 3),
        "minimum_sample_met": len(values) >= MIN_SAMPLE_PER_SIDE,
        "historical_screen_pass": bool(
            len(values) >= MIN_SAMPLE_PER_SIDE
            and net_expectancy is not None and net_expectancy > MIN_NET_EXPECTANCY_R
            and isinstance(profit_factor, (int, float)) and profit_factor >= MIN_PROFIT_FACTOR
        ),
    }


def main() -> None:
    if not HISTORY.exists():
        raise SystemExit(f"Missing history file: {HISTORY}")
    raw = json.loads(HISTORY.read_text(encoding="utf-8"))
    records = raw.get("records", [])
    closed = [item for item in records if item.get("status") in {"LOSS", "WIN_TP1", "WIN_TP2"}]
    by_side = {
        side: summarize([item for item in closed if item.get("side") == side])
        for side in ("BUY", "SELL")
    }
    markets = sorted({str(item.get("market", "UNKNOWN")) for item in closed})
    by_market = {market: summarize([item for item in closed if item.get("market") == market]) for market in markets}

    report = {
        "report_type": "historical_paper_signal_screen",
        "source": str(HISTORY),
        "closed_records": len(closed),
        "open_records": sum(item.get("status") == "OPEN" for item in records),
        "by_side": by_side,
        "by_market": by_market,
        "live_trading_eligibility": "BLOCKED",
        "eligibility_reason": (
            "This is an in-sample paper/OHLC history, not an independently collected "
            "out-of-sample test with executable fills, fees, spread and slippage. "
            "Passing this screen alone must never enable live alerts."
        ),
        "screen_thresholds": {
            "minimum_closed_records_per_side": MIN_SAMPLE_PER_SIDE,
            "minimum_net_expectancy_r_after_cost_stress": MIN_NET_EXPECTANCY_R,
            "minimum_profit_factor_before_costs": MIN_PROFIT_FACTOR,
            "estimated_cost_stress_r_per_trade": COST_STRESS_R,
        },
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
