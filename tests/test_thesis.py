"""논지 추적 순수 계산 (thesis.py)"""

import unittest

import thesis as T


def fin_rows():
    # (year, reprt, fs, acc, cur, cur_add, prev, prev_add, rcept) — 원 단위
    E = 1e8
    rows = []
    for y, qv in ((2025, (100, 110, 120, 130)), (2026, (130, 150, 180, None))):
        for i, rp in enumerate(('11013', '11012', '11014')):
            add = sum(qv[:i + 1]) * E
            py = (100, 110, 120)[i] * E if y == 2026 else None
            pya = sum((100, 110, 120)[:i + 1]) * E if y == 2026 else None
            rows.append((y, rp, 'CFS', 'op', qv[i] * E, add, py, pya, f'{y}{5 + 3 * i:02d}15000001'))
        if qv[3] is not None:
            rows.append((y, '11011', 'CFS', 'op', sum(qv) * E, None, None, None, f'{y + 1}0315000001'))
    return rows


class TestQuarters(unittest.TestCase):
    def test_fin_q4_and_dates(self):
        qs = T.quarters_from_fin(fin_rows())
        self.assertEqual([(r['y'], r['q']) for r in qs], [(2025, 1), (2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)])
        q4 = qs[3]
        self.assertAlmostEqual(q4['op'], 130.0)                 # 연간 460 − 3분기 누적 330
        self.assertEqual(q4['d'], '2026-03-15')
        self.assertAlmostEqual(qs[-1]['op_py'], 120.0)

    def test_yoy_and_accel(self):
        ys = T.yoy_series(T.quarters_from_fin(fin_rows()), 'op')
        self.assertAlmostEqual(ys[-1]['v'], 0.5)               # 180 ÷ 120 − 1
        self.assertAlmostEqual(ys[-2]['v'], 150 / 110 - 1, places=4)
        a = T.accel(ys)
        self.assertEqual(a['st'], '가속')
        self.assertEqual(a['q'], '3Q26')
        self.assertEqual(a['was'], '가속')                     # 2Q26 +36% vs 1Q26 +30%

    def test_accel_words(self):
        mk = lambda vs: [{'q': f'{i}', 'd': None, 'v': v} for i, v in enumerate(vs)]
        self.assertEqual(T.accel(mk([0.30, 0.31]))['st'], '비슷')
        self.assertEqual(T.accel(mk([0.30, 0.10]))['st'], '둔화')
        a = T.accel(mk([-0.5, -0.2]))
        self.assertEqual((a['st'], a['word']), ('가속', '감소 폭 축소'))
        self.assertEqual(T.accel(mk([5.0, 2.0]))['st'], '기저 작음')
        self.assertIsNone(T.accel(mk([None, 0.2])))

    def test_negative_base(self):
        qs = [{'y': 2025, 'q': 1, 'd': '2025-05-15', 'op': -10}, {'y': 2026, 'q': 1, 'd': '2026-05-15', 'op': 20}]
        ys = T.yoy_series(qs, 'op')
        self.assertIsNone(ys[-1]['v'])
        self.assertEqual(ys[-1]['note'], '흑자전환')

    def test_ttm_and_por(self):
        qs = T.quarters_from_fin(fin_rows())
        tt = T.ttm_points(qs)
        self.assertEqual(tt[0], ('2026-03-15', 460.0))
        self.assertEqual(tt[-1][1], 130 + 130 + 150 + 180)
        por = T.por_series([('2026-01-02', 4600), ('2026-03-16', 4600)], tt)
        self.assertEqual(por, [('2026-01-02', None), ('2026-03-16', 10.0)])


class TestRevision(unittest.TestCase):
    def test_streak(self):
        snaps = [('2026-11-01', 100), ('2026-11-02', 100.05), ('2026-11-03', 102), ('2026-11-04', 103)]
        evs = T.revisions(snaps)
        self.assertEqual(len(evs), 2)                            # 0.05% 는 리비전이 아니다
        r = T.rev_streak(evs, snaps)
        self.assertEqual(r['st'], '2회 연속 상향')
        self.assertEqual((r['n'], r['snaps'], r['d']), (2, 4, '2026-11-04'))
        r2 = T.rev_streak(T.revisions([('a', 100), ('b', 101), ('c', 99)]), [])
        self.assertIsNone(r2['st'])


class TestPeg(unittest.TestCase):
    def test_ni(self):
        s = {'ni': [[2026, 100, 1], [2027, 120, 1], [2028, 144, 1]]}
        p = T.peg(s, 4800, 2026)
        self.assertEqual(p['basis'], 'ni')
        self.assertEqual(p['mult'], 40.0)                        # 4800 ÷ 120
        self.assertAlmostEqual(p['g'], 0.2)
        self.assertEqual(p['ratio'], 2.0)
        self.assertTrue(p['flag'])                               # 40 > 20 × 1.5

    def test_op_fallback_and_loss(self):
        p = T.peg({'op': [[2026, 100, 1], [2027, 150, 1], [2028, 225, 1]]}, 1500, 2026)
        self.assertEqual((p['basis'], p['mult'], p['flag']), ('op', 10.0, False))
        p = T.peg({'ni': [[2026, -5, 1], [2027, 10, 1], [2028, 20, 1]]}, 1000, 2026)
        self.assertIsNone(p['g'])
        self.assertIn('적자', p['why'])
        p = T.peg({'ni': [[2026, 100, 1], [2027, 90, 1], [2028, 80, 1]]}, 1800, 2026)
        self.assertTrue(p['flag'])
        self.assertIsNone(p['ratio'])


class TestBand(unittest.TestCase):
    band = {'bear': 10, 'base': 15, 'bull': 20}

    def test_zone_pos(self):
        self.assertEqual(T.zone(12, self.band), 'Bear~Base')
        self.assertEqual(T.zone(21, self.band), 'Bull 위')
        self.assertEqual(T.position(15, self.band), 0.5)
        self.assertEqual(T.position(100, self.band), 1.15)

    def test_persist(self):
        pts = [('d1', 12), ('d2', 21), ('d3', 22)]
        ck = T.band_check(pts, self.band, 'up', 3)
        self.assertEqual((ck['state'], ck['run'], ck['since']), ('watch', 2, 'd2'))
        ck = T.band_check(pts, self.band, 'up', 2)
        self.assertEqual(ck['state'], 'up')
        ck = T.band_check(pts, self.band, 'down', 1)             # 위로 나갔지만 이탈 쪽이 아니다
        self.assertEqual(ck['state'], 'watch')
        self.assertFalse(ck['counted'])

    def test_auto_band(self):
        pts = [(f'2026-01-{i + 1:02d}', float(i)) for i in range(9)]
        b = T.auto_band(pts, '2026-01-09')
        self.assertEqual((b['bear'], b['base'], b['bull'], b['n']), (2.0, 4.0, 6.0, 9))
        self.assertIsNone(T.auto_band(pts[:3], '2026-01-09'))

    def test_spec(self):
        self.assertEqual(T.chart_spec({'k': 'por', 'band': 'auto'})['basis'], 'ttm')
        self.assertEqual(T.chart_spec({'k': 'mcap'})['out'], 'up')
        self.assertEqual(T.chart_spec({'k': 'op_yoy'})['out'], 'down')
        self.assertIn('err', T.chart_spec({'k': 'mcap', 'band': {'bear': 3, 'base': 2, 'bull': 1}}))
        self.assertIn('err', T.chart_spec({'k': 'pqc'}))
        self.assertIn('err', T.chart_spec({'k': 'xx'}))
        self.assertEqual([c['k'] for c in T.default_charts('x_dram')], ['op_est', 'op_yoy', 'por', 'pqc'])
        self.assertEqual(len(T.default_charts(None)), 3)

    def test_pick_pqc(self):
        ls = [{'sid': 'a', 'verdict': '참고', 'w': 0.9}, {'sid': 'b', 'verdict': '검증', 'w': 0.2}, {'sid': 'c', 'verdict': '표본 부족', 'w': 1}]
        self.assertEqual(T.pick_pqc_link(ls)['sid'], 'b')
        self.assertIsNone(T.pick_pqc_link([]))

    def test_yoy3(self):
        months = [f'{2024 + i // 12}-{i % 12 + 1:02d}' for i in range(15)]
        usd = [10.0] * 12 + [20.0, 20.0, 20.0]
        self.assertEqual(T.yoy3_monthly(usd, months), [('2025-03', 1.0)])


class TestAlertsPublic(unittest.TestCase):
    def stock(self):
        return {'c': '000001', 'status': '', 'thesis': '내 논지', 'memo': 'm', 'src': 'watch',
                'charts': [{'k': 'mcap', 'label': '시총', 'band': {'bear': 1, 'base': 2, 'bull': 3}, 'memo': 'x',
                            'check': {'state': 'up', 'since': '2026-12-01'}}],
                'accel': {'op': {'st': '둔화', 'word': '둔화', 'was': '가속', 'q': '3Q26', 'd': '2026-11-14', 'prev': 0.5, 'last': 0.2}},
                'rev': {'st': '2회 연속 상향', 'd': '2026-12-03', 'fy': '27'}}

    def test_alerts(self):
        al = T.alerts_for(self.stock(), '2026-12-08')
        self.assertEqual({(a['k'], a['tone']) for a in al}, {('band', 'check'), ('accel', 'bad'), ('rev', 'good')})
        self.assertEqual(T.alerts_for(self.stock(), '2027-03-01'), [])     # 30일 지나면 없다

    def test_public(self):
        st = self.stock()
        auto = {'c': '000002', 'src': 'auto', 'auto1': False, 'charts': []}               # 사람이 1티어로 고정해서 들어온 자동 초안
        st = dict(st, c='000001', src='auto', auto1=True)                                 # 자동 1티어 — 공개판에 남는다
        data = {'stocks': [st, auto], 'alerts': T.alerts_for(st, '2026-12-08'), 'counts': {'stocks': 2, 'watch': 1, 'band_set': 1},
                'src': {'watch': 1, 'list': '2026-12-07'}}
        pub = T.public_view(data)
        self.assertEqual([s['c'] for s in pub['stocks']], ['000001'])
        watch_only = dict(st, c='000003', src='watch', auto1=True)         # 설정 종목은 자동 1티어여도 뺀다
        self.assertEqual((pub['counts']['watch'], pub['counts']['band_set'], 'watch' in pub['src']), (0, None, False))
        self.assertEqual([s['c'] for s in T.public_view(dict(data, stocks=[st, auto, watch_only]))['stocks']], ['000001'])
        s = pub['stocks'][0]
        self.assertNotIn('thesis', s)
        self.assertNotIn('memo', s)
        self.assertNotIn('band', s['charts'][0])
        self.assertNotIn('check', s['charts'][0])
        self.assertNotIn('band', {a['k'] for a in pub['alerts']})


if __name__ == '__main__':
    unittest.main()
