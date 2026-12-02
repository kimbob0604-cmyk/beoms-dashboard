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


if __name__ == '__main__':
    unittest.main()
