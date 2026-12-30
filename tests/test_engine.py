import unittest
from engine import ema, rsi, build_levels, parse_mark

class EngineTests(unittest.TestCase):
    def test_ema_tracks_uptrend(self):
        values=list(range(1,61))
        self.assertGreater(ema(values,20),ema(values,50))

    def test_rsi_is_bounded(self):
        value=rsi([100+i*0.2+(i%2)*0.1 for i in range(40)])
        self.assertGreaterEqual(value,0)
        self.assertLessEqual(value,100)

    def test_buy_levels_keep_buy_direction(self):
        levels=build_levels('BUY',100,2)
        self.assertLess(levels['sl'],100)
        self.assertGreater(levels['tp1'],100)
        self.assertGreater(levels['tp2'],levels['tp1'])

    def test_sell_levels_keep_sell_direction(self):
        levels=build_levels('SELL',100,2)
        self.assertGreater(levels['sl'],100)
        self.assertLess(levels['tp1'],100)
        self.assertLess(levels['tp2'],levels['tp1'])

    def test_invalid_direction_is_rejected(self):
        with self.assertRaises(ValueError): build_levels('HOLD',100,2)

    def test_mark_candles_are_sorted(self):
        rows=[{'t':2000,'o':'2','h':'3','l':'1','c':'2.5'},{'t':1000,'o':'1','h':'2','l':'0.5','c':'1.5'}]
        self.assertEqual([x['time'] for x in parse_mark(rows)],[1000,2000])

if __name__=='__main__': unittest.main()
