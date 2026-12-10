import unittest
from datetime import date

import weekly_list as W

NOW = {'A': (1, 120000), 'B': (1, 30000), 'C': (1, 9000), 'D': (2, 5000), 'E': (3, 4000)}
PREV = {'A': (1, 100000), 'C': (2, 8000), 'F': (1, 7000), 'D': (1, 5200), 'G': (3, 100)}
NAMES = {'A': '에이', 'B': '비', 'C': '씨', 'D': '디', 'F': '에프'}


class Weekly(unittest.TestCase):
    def test_friday(self):
        self.assertEqual(W.friday_on_or_before(date(2026, 12, 4)), date(2026, 12, 4))
        self.assertEqual(W.friday_on_or_before(date(2026, 12, 8)), date(2026, 12, 4))
        self.assertEqual(W.friday_on_or_before(date(2026, 12, 6)), date(2026, 12, 4))

    def test_pick_days(self):
        days = ['2026-11-26', '2026-11-27', '2026-12-03', '2026-12-04', '2026-12-07']
        self.assertEqual(W.pick_days(days, '2026-12-04'), ('2026-12-04', '2026-11-27'))
        self.assertEqual(W.pick_days(days, '2026-12-05'), ('2026-12-04', '2026-11-27'))
        self.assertEqual(W.pick_days(['2026-12-07'], '2026-12-11'), ('2026-12-07', None))
        self.assertEqual(W.pick_days(['2026-12-07'], '2026-12-04'), (None, None))

    def test_diff(self):
        d = W.diff(NOW, PREV)
        self.assertEqual((d['in'], d['out'], d['keep']), (['B', 'C'], ['F', 'D'], ['A']))
        self.assertTrue(W.diff(NOW, None)['start'])

    def test_render(self):
        md = W.render('2026-12-04', '2026-12-04', '2026-11-27', NOW, PREV, NAMES,
                      {'B': {'w': '반도체', 'sig': ['52주 신고가', '동반 순매수', '셋째']}})
        self.assertIn('(12/4 금 기준)', md)
        self.assertIn('들어옴 2 · 나감 2 · 유지 1', md)
        self.assertIn('| 비 | 반도체 | 3조 0억 | 리스트 밖 | 52주 신고가 / 동반 순매수 |', md)
        self.assertIn('| 씨 | – | 9,000억 | 2티어 | – |', md)
        self.assertIn('| 디 | 5,200억 | 2티어 |', md)
        self.assertIn('| 에프 | 7,000억 | 리스트 밖 |', md)
        self.assertIn('| 에이 | 12조 0억 | +20.0% |', md)

    def test_render_start(self):
        md = W.render('2026-12-04', '2026-12-04', None, NOW, None, NAMES, {})
        self.assertIn('티어 기록은 12/4 부터', md)
        self.assertNotIn('### 들어옴', md)
        self.assertIn('| 에이 |', md)


if __name__ == '__main__':
    unittest.main()
