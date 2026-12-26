"""weekly_defense 계산 확인"""
import json
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import weekly_defense as w


class T(unittest.TestCase):
    def test_share(self):
        tv = pd.DataFrame({'a': [1.0, 2.0], 'b': [3.0, None]}, index=['d1', 'd2'])
        self.assertEqual(w.share(tv, {'g': ['a', 'b']}, pd.Series([40.0, 20.0], index=['d1', 'd2'])).g.tolist(), [10.0, 10.0])

    def test_event_change(self):
        s = pd.Series([1.0] * 20 + [3.0] * 5 + [9.0], index=[f'2026-01-{i:02d}' for i in range(1, 27)])
        self.assertEqual(w.event_change(s, '2026-01-21'), 3.0)

    def test_drop_new(self):
        self.assertEqual(w.drop_new({'g': ['a', 'b']}, {'a': '2020-01-01', 'b': '2026-01-01'}, '2025-11-01'), ({'g': ['a']}, ['b']))

    def test_color(self):
        self.assertEqual(w.color(1.0), ('#eeeeee', '#111'))
        self.assertEqual(w.color(9.0)[0], '#900000')

    def test_config(self):
        c = json.loads(w.CONF.read_text(encoding='utf-8'))
        self.assertEqual(set(c['budget']), set(c['us']))
        self.assertTrue(set(c['earnings']) <= {d for d, _ in c['events']})


if __name__ == '__main__':
    unittest.main()
