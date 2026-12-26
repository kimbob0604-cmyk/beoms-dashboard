import json
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import weekly_bm as B


class T(unittest.TestCase):
    def test_no_overlap(self):
        B.assign(json.loads(B.CONF.read_text(encoding='utf-8')), {}, {})
        with self.assertRaises(ValueError):
            B.assign({'groups': [{'name': 'a', 'stocks': ['x']}, {'name': 'b', 'stocks': ['x']}], 'rest': 'r'}, {}, {})

    def test_stock_before_sector(self):
        conf = {'groups': [{'name': '반도체', 'naver': ['반']}, {'name': '메모리', 'stocks': ['삼성전자']}], 'rest': '기타'}
        g = B.assign(conf, {'1': '삼성전자', '2': '장비', '3': '없음'}, {'1': '반', '2': '반'})
        self.assertEqual(g, {'1': '메모리', '2': '반도체', '3': '기타'})

    def test_share_and_new(self):
        d = ['2026-12-14', '2026-12-15', '2026-12-21', '2026-12-22']
        p = pd.DataFrame([(x, 'A', 60.0) for x in d] + [(d[2], 'N', 40.0), (d[3], 'N', 40.0)], columns=['date', 'code', 'tv'])
        a, n, s, tot, fresh = B.shares(p, {'A': '가', 'N': '나'}, {'A': '2020-01-01', 'N': d[2]}, ['2026-12-11', '2026-12-18', '2026-12-25'])
        self.assertEqual(a['2026-12-18'].to_dict(), {'가': 100.0, '나': 0.0})
        self.assertAlmostEqual(a.at['가', '2026-12-25'], 60)
        self.assertAlmostEqual(n.at['나', '2026-12-25'], 40)
        self.assertEqual(n.at['가', '2026-12-25'], 0)
        self.assertEqual(fresh, {'N'})
        self.assertEqual(tot['2026-12-25'], 200)


if __name__ == '__main__':
    unittest.main()
