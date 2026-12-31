import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from build_charts import clean


def bar(o, h, l, c, v, chg):
    return {'open': o, 'high': h, 'low': l, 'close': c, 'volume': v, 'chg': chg}


class CleanTest(unittest.TestCase):
    def test_halt_days_take_close(self):
        out = clean([bar(100, 110, 90, 100, 5, 0.0), bar(0, 0, 0, 100, 0, 0.0)])
        self.assertEqual([out[1][k] for k in ('open', 'high', 'low')], [100, 100, 100])

    def test_split_rescales_past(self):
        # 10:1 분할 뒤 첫날: 기준가 5,440, 종가 5,010 (-7.9%)
        out = clean([bar(53500, 54900, 53400, 54400, 19328, 4.62),
                     bar(0, 0, 0, 54400, 0, 0.0),
                     bar(4950, 5900, 4950, 5010, 232781, -7.9)])
        self.assertEqual(out[0]['close'], 5440)
        self.assertEqual(out[0]['high'], 5490)
        self.assertAlmostEqual(out[0]['volume'], 193280, delta=20)
        self.assertEqual(out[1]['low'], 5440)
        self.assertEqual(out[2]['close'], 5010)

    def test_rounding_noise_and_missing_change_untouched(self):
        rows = [bar(None, None, None, 1003, None, None), bar(1000, 1010, 990, 1000, 1, -0.3),
                bar(None, None, None, 1500, None, None)]
        out = clean(rows)
        self.assertEqual([r['close'] for r in out], [1003, 1000, 1500])
        self.assertIsNone(out[2]['low'])


if __name__ == '__main__':
    unittest.main()
