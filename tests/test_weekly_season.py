import json
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import weekly_bm as B
import weekly_season as S


class T(unittest.TestCase):
    def test_window_over_new_year(self):
        s = pd.DataFrame([('2024-11', 1), ('2024-12', 2), ('2025-01', 3), ('2025-11', 9)], columns=['m', 'x'])
        self.assertEqual(S.window(s, [11, 12, 1]).to_dict(), {2024: 6})
        self.assertEqual(S.window(s, [11]).to_dict(), {2024: 1, 2025: 9})

    def test_only_known_reports(self):
        f = pd.DataFrame([('A', 2025, r, 'CFS', 5, 20, 5, 10) for r in S.KNOWN], columns=['code', 'year', 'reprt', 'fs', 'cur', 'cur_add', 'prev', 'prev_add'])
        q = S.clean_fin(f).set_index('reprt')
        self.assertEqual(q.am.to_dict(), {'11013': '2025-06', '11012': '2025-09', '11014': '2025-12', '11011': '2026-04'})
        self.assertEqual((q.at['11014', 'c'], q.at['11011', 'c']), (20, 5))

    def test_config_names_exist(self):
        g = {x['name'] for x in json.loads(B.CONF.read_text(encoding='utf-8'))['groups']}
        self.assertFalse({r['group'] for r in json.loads(S.CONF.read_text(encoding='utf-8'))['rows']} - g)


if __name__ == '__main__':
    unittest.main()
