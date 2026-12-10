import math
import unittest

import season as S


def months(y0, y1):
    return [f'{y}-{m:02d}' for y in range(y0, y1 + 1) for m in range(1, 13)]


class Basics(unittest.TestCase):
    def test_ym_add(self):
        self.assertEqual(S.ym_add('2025-12', 1), '2026-01')
        self.assertEqual(S.ym_add('2026-01', -1), '2025-12')
        self.assertEqual(S.ym_add('2025-09', 4), '2026-01')

    def test_verdict(self):
        self.assertEqual(S.verdict(0.02, 0.7, 10, 0.01), '맞음')
        self.assertEqual(S.verdict(0.02, 0.5, 10, 0.01), '약함')          # 크지만 들쭉날쭉
        self.assertEqual(S.verdict(0.005, 0.9, 10, 0.01), '약함')         # 일관되지만 작다
        self.assertEqual(S.verdict(-0.02, 0.3, 10, 0.01), '반대')
        self.assertEqual(S.verdict(0.05, 1.0, 4, 0.01), '표본 부족')
        self.assertEqual(S.verdict(None, None, 0, 0.01), '표본 부족')

    def test_summ(self):
        s = S.summ([0.1, -0.2, 0.3, None])
        self.assertEqual((s['n'], s['med'], s['up']), (3, 0.1, round(2 / 3, 4)))
        self.assertIsNone(S.summ([None]))


class Returns(unittest.TestCase):
    def test_index_months(self):
        rows = [('KOSPI', '2025-12-30', 100), ('KOSPI', '2026-01-15', 120), ('KOSPI', '2026-01-30', 110),
                ('KOSPI', '2026-02-27', 99), ('KOSPI', '2026-04-30', 120)]
        m = S.index_months(rows)['KOSPI']
        self.assertEqual(m['2026-01'], 0.1)                  # 월말 종가끼리
        self.assertEqual(m['2026-02'], -0.1)
        self.assertNotIn('2026-04', m)                       # 3월이 비면 4월은 계산하지 않는다
        self.assertNotIn('2025-12', m)

    def test_stock_months(self):
        lg = math.log
        rows = [('A', '2026-01', 900, lg(1.1), 20, 0), ('A', '2026-02', 1100, lg(1.1) + lg(1.1), 19, 0),
                ('A', '2026-03', 1000, lg(0.5), 21, 1),    # 큰 날이 있는 달은 뺀다
                ('B', '2026-02', 5000, lg(2.0), 3, 0)]      # 상장 첫 달 (전달 없음)
        sm = S.stock_months(rows)
        self.assertAlmostEqual(sm['A']['2026-02'][0], 0.21)
        self.assertEqual(sm['A']['2026-02'][1:], (900, 1100))   # 전달 말 시총, 그달 말 시총
        self.assertNotIn('2026-01', sm['A'])
        self.assertNotIn('2026-03', sm['A'])
        self.assertNotIn('B', sm)

    def test_excess_panel_uses_prev_month_cap(self):
        sm = {'A': {'2026-02': (0.10, 900, 2000)}, 'B': {'2026-02': (0.30, 1500, 1400)}, 'C': {'2026-02': (3.0, 5000, 9000)}}
        im = {'KOSPI': {'2026-02': 0.05}}
        p = S.excess_panel(sm, im, {'A': 'KOSPI', 'B': 'KOSPI', 'C': 'KOSPI'}, 1000, '2026-11')
        self.assertNotIn('A', p['2026-02'])                  # 그달 말에 커졌어도 전달 말 900억이면 뺀다
        self.assertAlmostEqual(p['2026-02']['B'], 0.25)
        self.assertEqual(p['2026-02']['C'], S.EXCESS_CLIP)   # ±100% 로 자른다

    def test_basket_min_members(self):
        p = {'2026-01': {c: 0.01 * i for i, c in enumerate('ABCDE')}, '2026-02': {c: 0.1 for c in 'ABCD'}}
        b = S.basket(p, 'ABCDEF', 5)
        self.assertEqual(list(b), ['2026-01'])
        self.assertAlmostEqual(b['2026-01'][0], 0.02)
        self.assertEqual(b['2026-01'][1], 5)


class Tables(unittest.TestCase):
    def test_market_calendar(self):
        im = {'KOSPI': {'2024-05': 0.02, '2025-05': -0.01, '2026-05': 0.03, '2026-12': 0.05}}
        mc = S.market_calendar(im, '2026-11', '2026-12', 2026, start=2024)['KOSPI']
        may = mc['months'][4]
        self.assertEqual((may['n'], may['med'], may['now']), (3, 0.02, 0.03))
        dec = mc['months'][11]
        self.assertEqual(dec['n'], 0)                        # 진행 중인 달은 통계에서 뺀다
        self.assertTrue(dec['now_part'])
        self.assertEqual(mc['grid']['2026'][11], 0.05)

    def test_sector_table(self):
        panel = {}
        for y in (2024, 2025, 2026):
            panel[f'{y}-03'] = {c: (0.02 if y != 2025 else -0.01) for c in 'ABCDE'}
            panel[f'{y}-03'].update({c: 0.5 for c in 'XYZ'})
        sector_of = {**{c: '화학' for c in 'ABCDE'}, **{c: '조선' for c in 'XYZ'}}
        rows = S.sector_table(panel, sector_of, {'화학': 5, '조선': 3})
        self.assertEqual([r['w'] for r in rows], ['화학'])     # 지금 5종목 미만 업종은 뺀다
        mar = rows[0]['cells'][2]
        self.assertEqual((mar['n'], mar['med'], mar['up']), (3, 0.02, round(2 / 3, 4)))
        self.assertEqual(rows[0]['cells'][0]['n'], 0)


class Hypotheses(unittest.TestCase):
    def test_h1_may_vs_aug(self):
        evs = []
        for y in ('2021', '2022', '2023', '2024', '2025'):
            evs += [{'rd': f'{y}-05-10', 'case': 'both', 'x5': 0.01, 'x20': 0.05},
                    {'rd': f'{y}-08-10', 'case': 'op', 'x5': 0.0, 'x20': -0.01},
                    {'rd': f'{y}-08-11', 'case': 'miss', 'x5': -0.1, 'x20': -0.3}]   # 하회는 안 센다
        h = S.h1_earn(evs)
        t = h['tests'][0]
        self.assertEqual((t['n'], t['e'], t['h'], t['v']), (5, 0.06, 1.0, '맞음'))
        self.assertEqual(h['months'][7]['x20']['n'], 5)

    def test_h2_q3(self):
        im = {'KOSPI': {}, 'KOSDAQ': {}}
        for y in range(2010, 2016):
            for mo in range(1, 13):
                im['KOSPI'][f'{y}-{mo:02d}'] = -0.02 if mo in (7, 8, 9) else 0.01
                im['KOSDAQ'][f'{y}-{mo:02d}'] = 0.0
        h = S.h2_q3(im, '2015-12')
        kp, kq = h['tests']
        self.assertEqual((kp['n'], kp['e'], kp['v']), (6, 0.03, '맞음'))
        self.assertEqual(kq['v'], '약함')

    def test_h3_rotation_uses_june_cap_and_jan_jun_rank(self):
        sm, mk = {}, {}
        im = {'KOSPI': {ym: 0.0 for ym in months(2020, 2025)}}
        for i in range(30):
            c = f'S{i:02d}'
            mk[c] = 'KOSPI'
            row = {}
            for ym in months(2020, 2025):
                mo = int(ym[5:])
                r = 0.0
                if mo <= 6:
                    r = 0.01 * i                         # i 가 클수록 상반기에 많이 올랐다
                elif mo in (9, 10, 11):
                    r = -0.02 if i >= 24 else (0.02 if i < 6 else 0.0)
                row[ym] = (r, 5000, 5000)
            sm[c] = row
        sm['TINY'] = {ym: (0.5 if int(ym[5:]) <= 6 else 0.0, 100, 100) for ym in months(2020, 2025)}
        mk['TINY'] = 'KOSPI'
        h = S.h3_rotation(sm, im, mk, '2025-11', start=2020)
        y = h['years'][0]
        self.assertEqual((y['n'], y['k']), (30, 6))          # 6월 말 3,000억 미만은 대상 밖
        self.assertLess(y['top'], 0)
        self.assertGreater(y['bot'], 0)
        self.assertEqual([t['v'] for t in h['tests']], ['맞음', '맞음'])

    def test_h4_spread_seasons(self):
        sm, mk = {}, {}
        for i in range(60):
            mk[f'Q{i}'], mk[f'P{i}'] = 'KOSDAQ', 'KOSPI'
            sm[f'Q{i}'] = {ym: (0.03 if int(ym[5:]) in S.THEME_MONTHS else 0.0, 1000, 1000) for ym in months(2015, 2021)}
            sm[f'P{i}'] = {ym: (0.0, 50000 + i, 50000) for ym in months(2015, 2021)}
        h = S.h4_size(sm, mk, '2021-12', start=2015)
        t = h['tests'][0]
        self.assertEqual(h['seasons'][0]['y'], '2015/16')
        self.assertEqual((t['n'], t['e'], t['v']), (6, 0.03, '맞음'))

    def test_h5_baskets(self):
        panel = {}
        for ym in months(2015, 2021):
            panel[ym] = {c: (0.01 if int(ym[5:]) in S.THEME_MONTHS else -0.01) for c in 'ABCDE'}
        h = S.h5_bio_robot(panel, {'바이오': 'ABCDE', '로봇': 'AB'}, '2021-12', start=2015)
        bio, rob = h['tests']
        self.assertEqual((bio['n'], bio['e'], bio['v']), (6, 0.05, '맞음'))
        self.assertEqual((rob['n'], rob['v']), (0, '표본 부족'))   # 5종목 미만 바구니

    def test_h6_ipo(self):
        self.assertEqual(S.h6_ipo(None)['na'], '자료 없음')
        rows = []
        for y in range(2020, 2026):
            rows.append({'ld': f'{y}-10-05', 'amt': 1000, 'x': {'d20': 0.1, 'd60': 0.2}})
            rows.append({'ld': f'{y}-03-05', 'amt': 1000, 'x': {'d20': 0.0, 'd60': 0.0}})
            rows.append({'ld': f'{y}-10-06', 'amt': 100, 'x': {'d20': -0.9, 'd60': -0.9}})   # 소형은 뺀다
        h = S.h6_ipo({'rows': rows})
        t = h['tests'][0]
        self.assertEqual((h['n'], h['n_aut'], t['n'], t['e'], t['v']), (12, 6, 6, 0.2, '맞음'))


if __name__ == '__main__':
    unittest.main()
