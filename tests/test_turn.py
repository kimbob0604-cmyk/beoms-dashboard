import unittest

import turn as T


def stock(close, high=None, tv=None, mc=5000, start=1):
    n = len(close)
    d = [f'2026-{1 + (start + i) // 28:02d}-{1 + (start + i) % 28:02d}' for i in range(n)]
    chg = [None] + [(close[i] / close[i - 1] - 1) * 100 for i in range(1, n)]
    return {'d': d, 'o': list(close), 'h': list(high or close), 'l': list(close), 'c': list(close), 'v': [1000] * n,
            'chg': chg, 'tv': list(tv or [10.0] * n), 'mc': [mc] * n}


class BasicsTest(unittest.TestCase):
    def test_adjust_follows_chg_not_raw_close(self):
        # 둘째 날 권리락으로 종가 1000 → 500 이지만 등락률은 +10% → 수정 종가는 1100
        self.assertAlmostEqual(T.adjust([1000, 500], [None, 10.0])[1], 1100)
        self.assertAlmostEqual(T.adjust([100, 110], [None, None])[1], 110)   # 등락률이 없으면 종가 비율

    def test_turnover_falls_back_to_close_times_volume(self):
        self.assertEqual(T.turnover([None, 5.0], [20000, 1], [50000, 1]), [10.0, 5.0])   # 2만 × 5만주 = 10억

    def test_classify_titles(self):
        self.assertEqual(T.classify('rights', '주요사항보고서(유상증자결정)'), 'rights')
        self.assertIsNone(T.classify('rights', '[기재정정]주요사항보고서(유상증자결정)'))
        self.assertIsNone(T.classify('rights', '유상증자결정(종속회사의주요경영사항)'))
        self.assertIsNone(T.classify('rights', '기타주요경영사항 (제3자배정 유상증자 결정 철회)'))
        self.assertEqual(T.classify('cb', '주요사항보고서(전환사채권발행결정)'), 'cb')
        self.assertEqual(T.classify('eb', '주요사항보고서(교환사채권발행결정)'), 'eb')
        self.assertEqual(T.classify('bw', '주요사항보고서(신주인수권부사채권발행결정)'), 'bw')
        self.assertEqual(T.classify('holder', '최대주주변경을수반하는주식양수도계약체결'), 'holder_sale')
        self.assertIsNone(T.classify('holder', '최대주주변경을수반하는주식양수도계약해제ㆍ취소등'))
        self.assertIsNone(T.classify('holder', '최대주주변경을수반하는주식담보제공계약체결'))
        self.assertIsNone(T.classify('buyback', '자기주식취득결정'))

    def test_drawdown_uses_252_day_window(self):
        adj = [200.0] * 10 + [100.0] * 252          # 252일보다 오래된 고점 200 은 빠진다
        self.assertAlmostEqual(T.drawdown(adj), 0.0)
        self.assertAlmostEqual(T.drawdown([100.0, 200.0, 150.0]), -0.25)


class ClimaxTest(unittest.TestCase):
    def build(self, spike=8.0, high_mult=1.10, run=True):
        close = [100.0] * 30 + [100 + (i * 1.2 if run else 0) for i in range(1, 62)]     # 60일 뒤 +72%
        n = len(close)
        tv = [10.0] * n
        high = list(close)
        close.append(close[-1])
        high.append(close[-1] * high_mult)
        tv.append(10.0 * spike)
        return stock(close, high, tv)

    def test_run_up_volume_burst_and_upper_tail(self):
        s = self.build()
        adj = T.adjust(s['c'], s['chg'])
        ev = T.climax_days(s, adj, T.turnover(s['tv'], s['c'], s['v']))
        self.assertEqual(len(ev), 1)
        self.assertAlmostEqual(ev[0]['x'], 8.0)
        self.assertLess(ev[0]['tail'], -0.05)
        self.assertGreater(ev[0]['run'], 0.5)

    def test_each_condition_is_needed(self):
        for kw in ({'spike': 4.0}, {'high_mult': 1.04}, {'run': False}):
            s = self.build(**kw)
            adj = T.adjust(s['c'], s['chg'])
            self.assertEqual(T.climax_days(s, adj, T.turnover(s['tv'], s['c'], s['v'])), [], kw)


class EmptyTest(unittest.TestCase):
    def build(self, tv_recent=2.0, mc=3000):
        close = [100.0] * 20 + [55.0 - i * 0.01 for i in range(240)]    # 고점 100 → 55 (-45%), 계속 조금씩 내려 신고가 아님
        tv = [20.0] * 192 + [tv_recent] * 68
        return stock(close, tv=tv, mc=mc)

    def test_empty_stock_and_signs(self):
        s = self.build()
        res = T.analyze({'000010': s}, [], {'000010': {'n': '가', 'mk': 'KOSPI', 'w': '반도체'}}, {'000010': {'m1': 0.05, 'op': 300.0}})
        self.assertEqual(res['counts']['empty'], 1)
        r = res['empty_rows'][0]
        self.assertEqual(r['signs'], ['rev'])               # 거래대금은 말랐고 60일 신고가도 아님
        self.assertAlmostEqual(r['por'], 3000 / 300.0, places=1)
        self.assertLess(r['r60'], 0.5)
        self.assertEqual(res['empty'][0]['c'], '000010')

    def test_not_empty_when_turnover_normal_or_small_or_not_down(self):
        self.assertEqual(T.analyze({'000010': self.build(tv_recent=15.0)}, [])['counts']['empty'], 0)    # 거래대금이 안 말랐다
        self.assertEqual(T.analyze({'000010': self.build(mc=900)}, [])['counts']['empty'], 0)            # 시총 1,000억 미만
        flat = stock([100.0] * 260, tv=[20.0] * 200 + [2.0] * 60)
        self.assertEqual(T.analyze({'000010': flat}, [])['counts']['empty'], 0)                         # 고점 대비 안 빠졌다
        self.assertEqual(T.analyze({'00001K': self.build()}, [])['counts']['empty'], 0)                 # 우선주

    def test_halted_stock_is_not_empty(self):
        # 최근 20거래일 거래대금 0 = 거래정지 → 소외주가 아니라 따로 센다
        res = T.analyze({'000010': self.build(tv_recent=0.0)}, [], {'000010': {'n': '가', 'mk': 'KOSPI'}})
        self.assertEqual(res['counts']['empty'], 0)
        self.assertEqual(res['counts']['halted'], 1)
        self.assertEqual(res['halted'], [{'c': '000010', 'n': '가'}])

    def test_sign_volume_recovery_and_new_high_and_order(self):
        a = self.build()                                      # 조짐 없음, 시총 큼
        a['mc'] = [9000] * len(a['c'])
        b = self.build()                                      # 20일 거래대금 회복, 시총 작음
        b['tv'] = b['tv'][:-20] + [12.0] * 20
        res = T.analyze({'000010': a, '000020': b}, [])
        self.assertEqual([r['c'] for r in res['empty_rows']], ['000020', '000010'])    # 조짐 있는 종목이 위
        self.assertIn('vol', res['empty_rows'][0]['signs'])


class AnalyzeTest(unittest.TestCase):
    def test_watch_needs_near_high(self):
        near = stock([100.0] * 130 + [95.0], mc=2000)
        far = stock([100.0] * 130 + [70.0], mc=2000)
        d = [{'c': '000010', 'd': '2026-12-01', 'k': 'cb', 't': '주요사항보고서(전환사채권발행결정)'},
             {'c': '000020', 'd': '2026-12-01', 'k': 'cb', 't': '주요사항보고서(전환사채권발행결정)'},
             {'c': '000010', 'd': '2026-12-02', 'k': 'rights', 't': '[기재정정]주요사항보고서(유상증자결정)'}]
        res = T.analyze({'000010': near, '000020': far}, d)
        self.assertEqual([w['c'] for w in res['watch']], ['000010'])
        self.assertEqual([z['k'] for z in res['watch'][0]['disc']], ['cb'])        # 정정 공시는 뺐다
        self.assertEqual(res['disc_stat'], {'stocks': 2, 'closest': -0.05, 'near': 1})
        self.assertEqual(res['peak'][0]['k'], 'cb')
        self.assertIn('52주 고점 -5%', res['peak'][0]['t'])

    def test_old_disclosure_outside_window_is_ignored(self):
        near = stock([100.0] * 131, mc=2000)
        d = [{'c': '000010', 'd': '2026-12-07', 'k': 'cb', 't': '주요사항보고서(전환사채권발행결정)'},
             {'c': '000010', 'd': '2026-10-01', 'k': 'eb', 't': '주요사항보고서(교환사채권발행결정)'}]
        res = T.analyze({'000010': near}, d)
        self.assertEqual([z['k'] for z in res['watch'][0]['disc']], ['cb'])

    def test_stock_without_last_day_is_skipped(self):
        a, b = stock([100.0] * 131), stock([100.0] * 130)
        self.assertEqual(T.analyze({'000010': a, '000020': b}, [])['n'], 1)


if __name__ == '__main__':
    unittest.main()
