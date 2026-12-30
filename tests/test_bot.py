import unittest
from bot import reverse_side, reversed_levels, ema, rsi, atr

class ReverseSignalTests(unittest.TestCase):
    def test_reverse_buy_becomes_sell(self):
        self.assertEqual(reverse_side("BUY"),"SELL")
    def test_reverse_sell_becomes_buy(self):
        self.assertEqual(reverse_side("SELL"),"BUY")
    def test_reversed_sell_levels(self):
        x=reversed_levels(100.0,"BUY",2.0)
        self.assertEqual(x["side"],"SELL")
        self.assertGreater(x["sl"],100.0)
        self.assertLess(x["tp1"],100.0)
        self.assertLess(x["tp2"],x["tp1"])
    def test_reversed_buy_levels(self):
        x=reversed_levels(100.0,"SELL",2.0)
        self.assertEqual(x["side"],"BUY")
        self.assertLess(x["sl"],100.0)
        self.assertGreater(x["tp1"],100.0)
        self.assertGreater(x["tp2"],x["tp1"])
    def test_invalid_side(self):
        with self.assertRaises(ValueError): reverse_side("HOLD")
    def test_indicators(self):
        values=[float(i) for i in range(1,80)]
        self.assertGreater(ema(values,20),ema(values,50))
        self.assertEqual(rsi(values),100.0)
    def test_atr_positive(self):
        candles=[{"high":i+2.0,"low":float(i),"close":i+1.0} for i in range(1,40)]
        self.assertGreater(atr(candles),0)

if __name__=="__main__": unittest.main()
