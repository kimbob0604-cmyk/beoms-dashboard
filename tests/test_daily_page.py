import unittest

import daily_page as DP


class PublicIpoTest(unittest.TestCase):
    def test_merges_same_day_stock_and_drops_holders(self):
        ipo = {'unlock_today': [
            {'d': '2026-12-08', 'c': '0117P0', 'n': 'A', 'k': '상장 6개월 뒤', 'val': 18.8, 'pct': 0.0359, 'days': 1.3, 'ch': 2.0, 'ret': -0.8, 'who': ['사람']},
            {'d': '2026-12-08', 'c': '0117P0', 'n': 'A', 'k': '기관 6개월 확약', 'val': 10.9, 'pct': 0.0208, 'days': 0.7, 'ch': 2.0, 'ret': -0.8, 'who': []}]}
        out = DP.public_ipo(ipo)['unlock_today']
        self.assertEqual(len(out), 1)
        self.assertNotIn('who', out[0])
        self.assertEqual(out[0]['k'], ['상장 6개월 뒤', '기관 6개월 확약'])
        self.assertAlmostEqual(out[0]['val'], 29.7)


class SectorStreakTest(unittest.TestCase):
    def test_streak_counts_same_sign_days_back_from_today(self):
        days = ['d1', 'd2', 'd3', 'd4']
        info = {f'00000{i}': {'n': f'S{i}', 'w': '화학', 'mc': 5000, 'ch': 1.0} for i in range(4)}
        info_prev = {c: dict(x) for c, x in info.items()}
        amt = {c: {'d1': -1.0, 'd2': 2.0, 'd3': 3.0, 'd4': 1.0} for c in info}
        sec = DP.sector_part(info, info_prev, amt, days, [])
        row = next(r for r in sec['persist'] if r['g'] == '화학')
        self.assertEqual(row['streak'], 3)
        self.assertEqual(row['amt'], 4)
        self.assertEqual(sec['in'][0]['g'], '화학')

    def test_holding_names_form_theme_group(self):
        self.assertEqual(DP.groups_of('1', {'n': '롯데지주', 'w': '식품'}), ['식품', '지주사'])
        self.assertEqual(DP.groups_of('1', {'n': 'F&F홀딩스', 'w': None}), ['지주사'])


if __name__ == '__main__':
    unittest.main()
