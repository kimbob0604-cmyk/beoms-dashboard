import unittest
from datetime import date, datetime

import us_earn as U


class HeadlineTest(unittest.TestCase):
    def test_amount(self):
        self.assertEqual(U.amount('$461.5M'), ('$', 461.5e6))
        self.assertEqual(U.amount('-$0.23'), ('$', -0.23))
        self.assertEqual(U.amount('$1.2B'), ('$', 1.2e9))
        self.assertEqual(U.amount('RMB3.2B'), ('RMB', 3.2e9))
        self.assertEqual(U.amount('C$0.50'), ('C$', 0.5))
        self.assertIsNone(U.amount('n/a'))

    def test_beat(self):
        h = U.parse_headline('Rubrik Non-GAAP EPS of $0.27 beats by $0.19, revenue of $461.5M beats by $31.03M')
        self.assertEqual(h['eps']['basis'], 'Non-GAAP')
        self.assertAlmostEqual(h['eps']['cons'], 0.08)
        self.assertAlmostEqual(h['rev']['cons'], 430.47e6)

    def test_miss_and_negative(self):
        h = U.parse_headline('Foo GAAP EPS of -$0.23 misses by $0.05, revenue of $1.2B misses by $10M')
        self.assertAlmostEqual(h['eps']['cons'], -0.18)
        self.assertAlmostEqual(h['rev']['cons'], 1.21e9)

    def test_inline_and_eps_only(self):
        h = U.parse_headline('Bar Non-GAAP EPS of $1.10 in-line')
        self.assertAlmostEqual(h['eps']['cons'], 1.10)
        self.assertNotIn('rev', h)

    def test_not_earnings(self):
        self.assertIsNone(U.parse_headline('Rubrik falls despite stronger-than-expected Q3 results and full-year guidance raise'))
        self.assertIsNone(U.parse_headline('Stocks to watch after hours: BE, RBRK, and NNE'))


class TextTest(unittest.TestCase):
    def test_table_rows(self):
        h = '<table><tr><td>Revenue</td><td>$</td><td>461,509</td><td>(48,7</td><td>)</td><td>12.5</td><td>%</td></tr></table><p>Rubrik reports</p>'
        t = U.html_to_text(h)
        self.assertIn('Revenue | 461,509 | (48,7) | 12.5%', t)
        self.assertIn('Rubrik reports', t)

    def test_unknown_numbers(self):
        src = 'Revenue 461,509 thousand; ARR $1,778.9 million; FCF 96.3'
        self.assertEqual(U.unknown_numbers('매출 461.5, ARR 1,778.9, FCF 96.3', src), [])
        self.assertEqual(U.unknown_numbers('영업이익 52.7', src), ['52.7'])
        self.assertEqual(U.unknown_numbers('마진 11.4% (계산치)', src), [])


class RuleTest(unittest.TestCase):
    def test_judge(self):
        w = {'NVDA'}
        self.assertTrue(U.judge({'sym': 'NVDA', 'mcap': 1e9, 'react': 0.0}, w)[1])
        self.assertTrue(U.judge({'sym': 'X', 'mcap': 60e9, 'react': 0.01}, w)[1])
        self.assertTrue(U.judge({'sym': 'RBRK', 'mcap': 23.4e9, 'react': -0.15, 'react_kind': '시간외'}, w)[1])
        self.assertFalse(U.judge({'sym': 'CHA', 'mcap': 2.0e9, 'react': 0.0215}, w)[1])
        self.assertFalse(U.judge({'sym': 'Y', 'mcap': 20e9, 'react': 0.03}, w)[1])

    def test_am_date(self):
        self.assertEqual(U.am_date(datetime(2026, 11, 30, 17, 40, tzinfo=U.ET)), date(2026, 11, 30))
        self.assertEqual(U.am_date(datetime(2026, 12, 1, 0, 30, tzinfo=U.ET)), date(2026, 11, 30))

    def test_price_line(self):
        p = {'prev': 112.89, 'close': 116.73, 'pre': None, 'ah': [('16:20', 106.67), ('17:35', 99.37)]}
        s = U.price_line(p, 'post')
        self.assertTrue(s.startswith('정규장 +3.4% $116.73 마감 → 시간외 16:20 ET -8.6%($106.67)'))


class AwakeTest(unittest.TestCase):
    def test_slept_since(self):
        import time
        wall, up = time.time(), time.monotonic()
        self.assertFalse(U.slept_since((wall, up)))
        self.assertTrue(U.slept_since((wall - 600, up)))       # 벽시계만 10분 흐름 = 그 사이 잠듦

    def test_tg_send_waits_and_retries(self):
        from unittest import mock
        ok = mock.Mock(status_code=200, json=lambda: {'ok': True})
        calls = []
        with mock.patch.object(U.requests, 'post', side_effect=[U.requests.ConnectionError('dns'), ok]), \
                mock.patch.object(U, 'wait_awake', side_effect=calls.append), mock.patch.object(U.time, 'sleep'):
            U.tg_send('hi', 't', 'c')
        self.assertEqual(calls, ['텔레그램 전송'])


class MultipleTest(unittest.TestCase):
    def test_fq_end_and_ttm(self):
        self.assertEqual(U.fq_end('Oct/2026'), date(2026, 10, 31))
        qs = [['2026-07-31', 0.5], ['2026-04-30', 0.05], ['2026-01-31', 0.18], ['2025-10-31', -0.02], ['2025-07-31', -0.58]]
        tot, yago = U.ttm(qs, date(2026, 10, 31))
        self.assertAlmostEqual(tot, 0.71)
        self.assertAlmostEqual(yago, -0.02)
        self.assertIsNone(U.ttm(qs[:3], date(2026, 10, 31)))              # 4분기가 안 되면 안 쓴다
        self.assertIsNone(U.ttm(qs, date(2027, 4, 30)))                   # 직전 분기가 빠져 있으면 안 쓴다

    def test_multiple_lines(self):
        snap = {'currency': 'USD', 'financialCurrency': 'USD',
                'adj_q': [['2026-07-31', 1.90], ['2026-04-30', 1.32], ['2026-01-31', 1.65], ['2025-10-31', 1.16]],
                'gaap_q': [['2026-07-31', 0.5], ['2026-04-30', 0.05], ['2026-01-31', 0.18], ['2025-10-31', -0.02]]}
        r = {'time': 'post', 'fq': 'Oct/2026', 'px': {'close': 336.0, 'ah': [('19:55', 304.0)]},
             'sa': {'parsed': {'eps': {'basis': 'Non-GAAP', 'actual': 1.68}}}}
        out = U.multiple_lines(r, snap, 0.74)
        self.assertIn('조정  EPS $6.03 → $6.55', out[1])                  # 6.03 − 1.16 + 1.68
        self.assertIn('PER 55.7x → 51.3x → 46.4x', out[1])
        self.assertIn('GAAP  EPS $0.71 → $1.47', out[2])                 # 0.71 − (−0.02) + 0.74
        self.assertEqual(U.multiple_lines(r, dict(snap, financialCurrency='CAD'), 0.74), [])


class FormatTest(unittest.TestCase):
    def test_clean_drops_vague(self):
        self.assertEqual(U.clean('cRPO +52% (계산치)'), 'cRPO +52%')
        self.assertEqual(U.clean('하락 원인은 자료상 확인 불가'), '')
        self.assertEqual(U.lines_of({'good': ['a', '확인 불가 b', 'c']}, 'good', 4), ['a', 'c'])

    def test_cons_lines(self):
        snap = {'currency': 'USD', 'financialCurrency': 'USD', 'fy_end': '2027-01-31',
                'adj_q': [['2026-07-31', 1.9]], 'surprise': [['2026-01-31', 0.1], ['2026-04-30', 0.06], ['2026-07-31', 0.08]],
                'est': {'0q': {'rev': 761e6, 'eps': 1.6, 'trend': {'current': 1.6, '30daysAgo': 1.5}},
                        '+1q': {'rev': 806e6, 'eps': 1.7}, '0y': {'rev': 3010e6, 'eps': 6.5}},
                'implied': {'move': 0.081}}
        r = {'fq': 'Oct/2026', 'snap': snap, 'react': -0.095,
             'sa': {'parsed': {'rev': {'actual': 781.7e6, 'cons': 761.8e6}, 'eps': {'basis': 'Non-GAAP', 'actual': 1.68, 'cons': 1.61}}}}
        j = {'guide': [{'label': '4Q', 'metric': 'rev', 'period_end': '2027-01', 'low': 814, 'high': 819, 'unit': 'M'},
                       {'label': 'FY27', 'span': 'y', 'metric': 'eps', 'period_end': '2027-01', 'low': 6.64, 'high': 6.68, 'unit': '$'}]}
        L = U.cons_lines(r, j)
        self.assertEqual(L[0], '✅ 매출 $781.7M vs $761.8M (+2.6%)')
        self.assertIn('최근 3분기 평균 +8.0%', L[1])
        self.assertEqual(L[2], '⬆ 4Q 매출 가이던스 $816.5M vs $806.0M (+1.3%)')
        self.assertEqual(L[3], '⬆ FY27 EPS 가이던스 $6.66 vs $6.50 (+2.5%)')
        self.assertEqual(L[4], '발표 전 30일 EPS 추정 +6.7% · 옵션 예상 ±8.1% → 실제 -9.5%')


if __name__ == '__main__':
    unittest.main()
