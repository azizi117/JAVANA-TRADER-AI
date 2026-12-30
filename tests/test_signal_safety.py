#!/usr/bin/env python3
"""Regression tests for JAVANA's signal safety and directional risk invariants."""
import unittest

import free_market_scan as scanner


class SignalSafetyTests(unittest.TestCase):
    def test_live_alerts_remain_paused_until_validation(self):
        self.assertFalse(scanner.LIVE_ALERTS_ENABLED)
        self.assertFalse(scanner.ENABLE_BUY_SIGNALS)
        self.assertFalse(scanner.ENABLE_SELL_SIGNALS)

    def test_risk_template_uses_consistent_r_multiples(self):
        result = scanner.risk_template(100.0, 98.0, 103.0, 105.0)
        self.assertEqual(result["stop_distance"], 2.0)
        self.assertEqual(result["reference_reward_tp1_per_1000"], 15.0)
        self.assertEqual(result["reference_reward_tp2_per_1000"], 25.0)

    def test_trend_gate_accepts_aligned_buy_and_rejects_opposite_sell(self):
        base = {
            "ema20": 105.0, "ema50": 100.0, "price": 106.0,
            "ema200": 95.0, "macd_hist": 1.0, "rsi": 58.0,
            "atr": 2.0, "atr_pct": 1.0, "adx_proxy": 25.0,
            "plus_di": 20.0, "minus_di": 10.0, "volume_ratio": 1.0,
        }
        frames = {tf: dict(base) for tf in ("5m", "15m", "1h", "4h")}
        self.assertTrue(scanner.advanced_strategy_gate(frames, "CRYPTO", "BUY")["passed"])
        self.assertFalse(scanner.advanced_strategy_gate(frames, "CRYPTO", "SELL")["passed"])


if __name__ == "__main__":
    unittest.main()
