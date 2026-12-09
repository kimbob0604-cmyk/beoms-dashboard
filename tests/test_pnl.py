import unittest

import kiwoom
import pnl


SNAP = {'at': '2026-12-09T10:00:00', 'asset': 12_000_000, 'eval': 10_000_000, 'loan': 0,
        'rows': [
            {'c': '005930', 'n': '삼성전자', 'q': 50, 'avg': 100_000, 'buy': 5_000_000, 'prev': 100_000, 'cur': 101_000},
            {'c': '000660', 'n': 'SK하이닉스', 'q': 10, 'avg': 600_000, 'buy': 6_000_000, 'prev': 500_000, 'cur': 500_000},
        ]}


class TestNum(unittest.TestCase):
    def test_padding_and_sign(self):
        self.assertEqual(kiwoom.num('000000017598258'), 17598258)
        self.assertEqual(kiwoom.num('-00000000196888'), -196888)
        self.assertEqual(kiwoom.num('+59000'), 59000)
        self.assertEqual(kiwoom.num('46.25'), 46.25)
        self.assertEqual(kiwoom.num(''), 0)
        self.assertEqual(kiwoom.num(None), 0)

    def test_only_read_apis(self):
        with self.assertRaises(kiwoom.KiwoomError):
            kiwoom.call('kt10000', {})           # 주식 매수주문 — 허용 목록에 없다
        self.assertFalse(any(a.startswith('kt10') for a in kiwoom.ALLOWED))   # kt10xxx = 주문 계열


class TestCompute(unittest.TestCase):
    def test_live_quotes(self):
        q = {'_d': '2026-12-09', '_t': '2026-12-09T10:30:00', '005930': [102_000, 2.0], '000660': [490_000, -2.0]}
        idx = [{'c': 'KOSPI', 'ch': 1.0}, {'c': 'KOSDAQ', 'ch': -0.5}]
        v = pnl.compute(SNAP, q, idx, '2026-12-09')
        # 주식 = 50×102,000 + 10×490,000 = 10,000,000 / 현금·기타 = 12,000,000 − 10,000,000
        self.assertEqual(v['stock'], 10_000_000)
        self.assertEqual(v['asset'], 12_000_000)
        # 오늘 손익 = 50×2,000 + 10×(−10,000) = 0
        self.assertEqual(v['day'], 0)
        self.assertAlmostEqual(v['day_ret'], 0)
        self.assertAlmostEqual(v['ex_kospi'], -1.0)
        self.assertEqual(v['pl'], 10_000_000 - 11_000_000)          # 테스트 값엔 수수료가 없다
        hy = [r for r in v['rows'] if r['c'] == '000660'][0]
        self.assertAlmostEqual(hy['avgr'], (490 / 600 - 1) * 100)
        self.assertTrue(hy['wrong'])                       # 평단 대비 −18% → '틀린 매매'
        self.assertEqual(v['wrong_n'], 1)

    def test_stale_quotes_fall_back_to_kiwoom(self):
        q = {'_d': '2026-12-08', '005930': [1, 0]}
        v = pnl.compute(SNAP, q, [], '2026-12-09')
        ss = [r for r in v['rows'] if r['c'] == '005930'][0]
        self.assertEqual(ss['px'], 101_000)
        self.assertEqual(ss['src'], 'kiwoom')
        self.assertEqual(v['day'], 50 * 1_000)
        self.assertAlmostEqual(v['day_ret'], 50_000 / (v['asset'] - 50_000) * 100)

    def test_fee_in_pl(self):
        snap = {**SNAP, 'rows': [{**SNAP['rows'][0], 'fee': 1_000}]}
        v = pnl.compute(snap, {}, [], '2026-12-09')
        self.assertEqual(v['pl'], 50 * 101_000 - 5_000_000 - 1_000)

    def test_marks_merge_same_day(self):
        rows = [{'d': '20261203', 'c': 'A', 'side': 'B', 'q': 10, 'px': 100},
                {'d': '20261203', 'c': 'A', 'side': 'B', 'q': 30, 'px': 120},
                {'d': '20261203', 'c': 'A', 'side': 'S', 'q': 5, 'px': 130},
                {'d': '20261204', 'c': 'B', 'side': 'B', 'q': 1, 'px': 1}]
        m = pnl.marks(rows, 'A')
        self.assertEqual(len(m), 2)
        self.assertEqual(m[0]['q'], 40)
        self.assertAlmostEqual(m[0]['px'], (10 * 100 + 30 * 120) / 40)    # 그날 평균 체결가

    def test_closed_codes(self):
        led = {'rows': [{'d': '20261201', 'c': 'A', 'n': 'a'}, {'d': '20261205', 'c': 'B', 'n': 'b'}, {'d': '20261206', 'c': 'H', 'n': 'h'}]}
        self.assertEqual([x['c'] for x in pnl.traded_codes(led, {'H'})], ['B', 'A'])

    def test_history_chain(self):
        h = pnl.history_view({'2026-12-08': {'day_ret': 10.0, 'kospi': 1.0, 'kosdaq': 0},
                              '2026-12-09': {'day_ret': -10.0, 'kospi': 1.0, 'kosdaq': 0}})
        self.assertAlmostEqual(h[-1]['cum'], (1.1 * 0.9 - 1) * 100)
        self.assertAlmostEqual(h[-1]['cum_kospi'], (1.01 ** 2 - 1) * 100)


if __name__ == '__main__':
    unittest.main()
