import sqlite3
import unittest
from unittest import mock
from datetime import date, datetime

import us_earn as U
import us_earn_weekly as W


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
    def test_clean_keeps_minus_sign(self):
        self.assertEqual(U.clean('-19%'), '-19%')
        self.assertEqual(U.clean('-16.4%(계산치)'), '-16.4%')
        self.assertEqual(U.clean('-$67M'), '-$67M')
        self.assertEqual(U.clean('- 3곳 신규'), '3곳 신규')
        self.assertEqual(U.clean('- 매출 상회 -'), '매출 상회')
        self.assertEqual(U.kpi_lines({'kpis': [{'name': '동일점', 'now': '-13%', 'prev': '-9%', 'dir': 'down'}]}), ['동일점  -13% (-9%) ↓'])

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

    def test_guide_currency_and_quantity(self):
        L = U.guide_lines({'guide': [
            {'label': 'FY27', 'metric': 'rev', 'name': '매출', 'low': 2530, 'high': 2560, 'unit': 'M', 'cur': '€'},
            {'label': 'FY27', 'metric': 'eps', 'name': '조정 EPS', 'low': 2.15, 'high': 2.3, 'unit': '$', 'note': '€ 기준'},
            {'label': '2Q', 'metric': 'other', 'name': '생산량', 'low': 110000, 'high': 125000, 'unit': 'lb', 'cur': None},
            {'label': '4Q', 'metric': 'rev', 'name': '매출', 'low': 814, 'high': 819, 'unit': 'M'}]})
        self.assertEqual(L[0], 'FY27 매출  €2,530M~2,560M')
        self.assertTrue(L[1].startswith('FY27 조정 EPS  €2.15~2.30'))
        self.assertEqual(L[2], '2Q 생산량  110,000lb~125,000lb')
        self.assertEqual(L[3], '4Q 매출  $814M~819M')


class WeeklyTest(unittest.TestCase):
    def test_week_and_window(self):
        mon = date(2026, 12, 7)
        self.assertEqual(W.week_monday(datetime(2026, 12, 11, 20, 0, tzinfo=U.ET)), mon)       # 토 10:00 KST
        self.assertEqual(W.week_monday(datetime(2026, 12, 14, 3, 0, tzinfo=U.ET)), mon)        # 월 17:00 KST
        self.assertEqual(W.week_monday(datetime(2026, 12, 11, 12, 0, tzinfo=U.ET)), date(2026, 11, 30))
        k = lambda d, h: datetime(2026, 12, d, h, 0, tzinfo=U.KST)
        self.assertEqual([W.in_window(mon, k(12, 9)), W.in_window(mon, k(12, 10)), W.in_window(mon, k(14, 17)), W.in_window(mon, k(14, 18))],
                         [False, True, True, False])
        self.assertEqual(W.keys(date(2026, 12, 28))[0], 'weekly:2026-W53')

    def test_reaction(self):
        days = [date(2026, 12, n) for n in (4, 7, 8, 9, 10, 11)]
        px = dict(zip(days, (100, 110, 99, 120, 130, 140)))
        a, b = W.reaction(px, days, date(2026, 12, 7), 'pre')
        self.assertAlmostEqual(a, 0.10), self.assertAlmostEqual(b, 0.40)
        a, b = W.reaction(px, days, date(2026, 12, 7), 'post')
        self.assertAlmostEqual(a, -0.10), self.assertAlmostEqual(b, 140 / 110 - 1)
        self.assertIsNone(W.reaction(px, days, date(2026, 12, 11), 'post'))
        self.assertIsNone(W.reaction(px, days, date(2026, 12, 7), 'na'))

    def test_verdicts(self):
        self.assertEqual(W.verdicts('<b>━━ 컨센</b>\n➖ 매출 $1B vs $1B (+0.1%)\n❌ 조정 EPS $1.00 vs $1.10 (-9.1%)'), {'rev': 0, 'eps': -1})
        self.assertEqual(W.verdicts('본문만'), {})

    def test_grounded(self):
        src = '순계약액 -16.4%, AI 매출 $115B → $125B 상향, 1Q 총이익률 약 71%'
        self.assertTrue(W.grounded('FY27 AI 매출 $125B', src))
        self.assertTrue(W.grounded('순계약액 -16.4%', src))
        self.assertFalse(W.grounded('순계약액 +16.4%', src))
        self.assertFalse(W.grounded('AI 매출 $130B', src))

    def test_checked_needs_two_companies(self):
        done = [{'sym': 'A', 'full': '공급 부족', 'call': None}, {'sym': 'B', 'full': '재고 +5%', 'call': None}]
        j = {'themes': [{'title': '공급', 'items': [{'sym': 'A', 'text': '공급 부족'}]},
                        {'title': '둘', 'items': [{'sym': 'A', 'text': '공급 부족'}, {'sym': 'B', 'text': '재고 +5%'}]}],
             'korea': [{'sym': 'A', 'text': '공급 부족', 'check': '매수 추천'}], 'reasons': {'A': '공급 9% 부족', 'Z': '없는 회사'}}
        g = W.checked(j, done, {})
        self.assertEqual([t for t, _ in g['themes']], ['둘'])
        self.assertEqual((g['korea'], g['reasons']), ([], {}))

    def test_calendar_keeps_time(self):
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE cal (d TEXT, sym TEXT, at TEXT, data TEXT, PRIMARY KEY (d, sym))')
        d = date(2026, 12, 9)
        U.save_cal(c, d, [{'sym': 'AVGO', 'name': 'Broadcom', 'time': 'post', 'mcap': 1.0}])
        U.save_cal(c, d, [{'sym': 'AVGO', 'name': 'Broadcom', 'time': 'na', 'mcap': 1.0}])
        self.assertEqual(U.load_cal(c, d)['AVGO']['time'], 'post')

    def _cal_conn(self, d):
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE cal (d TEXT, sym TEXT, at TEXT, data TEXT, PRIMARY KEY (d, sym))')
        U.save_cal(c, d, [{'sym': 'AVGO', 'name': 'Broadcom', 'time': 'post', 'mcap': 1.0, 'fq': 'Oct/2026'}])
        return c

    def test_calendar_retries_then_succeeds(self):
        d = date(2026, 12, 17)
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'data': {'rows': [{'symbol': 'JBL', 'name': 'Jabil', 'time': 'time-pre-market',
                                                   'marketCap': '$30B', 'epsForecast': '$1.2', 'noOfEsts': 9,
                                                   'fiscalQuarterEnding': 'Nov/2026'}]}}
        ok.raise_for_status.return_value = None
        with mock.patch.object(U.requests, 'get', side_effect=[U.requests.ReadTimeout('slow'), ok]) as g, \
                mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, self._cal_conn(d))
        self.assertEqual((g.call_count, state, rows[0]['sym'], rows[0]['time']), (2, None, 'JBL', 'pre'))

    def test_calendar_timeout_falls_back_to_saved(self):
        d = date(2026, 12, 17)
        with mock.patch.object(U.requests, 'get', side_effect=U.requests.ReadTimeout('slow')) as g, \
                mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, self._cal_conn(d))
        self.assertEqual((g.call_count, state, rows[0]['sym'], rows[0]['time']), (U.CAL_TRIES, 'cached', 'AVGO', 'post'))

    def test_calendar_timeout_without_saved_is_failed_not_raised(self):
        d = date(2026, 12, 17)
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE cal (d TEXT, sym TEXT, at TEXT, data TEXT, PRIMARY KEY (d, sym))')
        with mock.patch.object(U.requests, 'get', side_effect=U.requests.ConnectTimeout('slow')), \
                mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, c)  # 대체 원천도 같은 예외로 실패한다
        self.assertEqual((rows, state), ([], 'failed'))

    def test_calendar_403_does_not_retry(self):
        d = date(2026, 12, 17)
        bad = mock.Mock(status_code=403)
        bad.raise_for_status.side_effect = U.requests.HTTPError('403', response=bad)
        with mock.patch.object(U.requests, 'get', return_value=bad) as g, mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, None)
        self.assertEqual((g.call_count, rows, state), (2, [], 'failed'))  # 나스닥 1회, 대체 원천 1회

    def test_calendar_fallback_source(self):
        d = date(2026, 12, 18)
        fb = mock.Mock(status_code=200)
        fb.raise_for_status.return_value = None
        fb.json.return_value = {'data': {'weeks': [{'weekOf': '2026-12-14', 'days': [
            {'date': '2026-12-18', 'day': 'Friday', 'symbols': [
                {'s': 'CCL', 'n': 'Carnival Corporation', 't': 'bmo', 'e': 0.22, 'm': 39450861214},
                {'s': 'MU', 'n': 'Micron', 't': 'amc', 'e': 38.4, 'm': 975827871661}]}]}]}}
        with mock.patch.object(U.requests, 'get', side_effect=[U.requests.ReadTimeout('slow')] * U.CAL_TRIES + [fb]), \
                mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, None)
        self.assertEqual((state, [r['sym'] for r in rows], rows[0]['time'], rows[1]['time']),
                         ('fallback', ['CCL', 'MU'], 'pre', 'post'))



class PreventionTest(unittest.TestCase):
    def _sent_conn(self, keys=()):
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE sent (key TEXT PRIMARY KEY, kind TEXT, d TEXT, sym TEXT, at TEXT, body TEXT, meta TEXT)')
        for k in keys:
            c.execute('INSERT INTO sent VALUES (?,?,?,?,?,?,?)', (k, 'overview', '2026-12-16', '', '2026-12-17T07:40:00+09:00', 'x', '{}'))
        c.commit()
        return c

    def test_fallback_retries_then_succeeds(self):
        d = date(2026, 12, 17)
        fb = mock.Mock(status_code=200)
        fb.raise_for_status.return_value = None
        fb.json.return_value = {'data': {'weeks': [{'days': [
            {'date': '2026-12-17', 'symbols': [{'s': 'MU', 'n': 'Micron', 't': 'amc', 'e': 1.0, 'm': 10}]}]}]}}
        with mock.patch.object(U.requests, 'get', side_effect=[U.requests.ReadTimeout('slow')] * U.CAL_TRIES +
                               [U.requests.ReadTimeout('slow'), fb]), mock.patch.object(U.time, 'sleep'):
            rows, state = U.calendar_rows(d, None)
        self.assertEqual((state, [r['sym'] for r in rows]), ('fallback', ['MU']))

    def test_deliver_dedup_key_blocks_second_send(self):
        c = self._sent_conn(['overview:am:2026-12-17'])
        with mock.patch.object(U, 'tg_target', return_value=('t', 'c', True)), \
                mock.patch.object(U, 'tg_send') as send, \
                mock.patch.object(U, 'PREVIEW') as prev:
            prev.mkdir.return_value = None
            prev.__truediv__.return_value.write_text.return_value = None
            self.assertFalse(U.deliver(c, 'overview:am:2026-12-17', 'overview', date(2026, 12, 17), '', 'x', False))
        send.assert_not_called()

    def test_tg_send_retries_429(self):
        limited = mock.Mock(status_code=429, text='slow down')
        limited.json.return_value = {'ok': False, 'parameters': {'retry_after': 2}}
        ok = mock.Mock(status_code=200, text='ok')
        ok.json.return_value = {'ok': True}
        with mock.patch.object(U.requests, 'post', side_effect=[limited, ok]) as post, \
                mock.patch.object(U.time, 'sleep') as sleep:
            U.tg_send('hi', 't', 'c')
        self.assertEqual(post.call_count, 2)
        self.assertIn(mock.call(2), sleep.call_args_list)

    def test_missed_am_days_skips_sent_weekend_and_excluded(self):
        # 2026-12-18 금요일 기준 최근 4일은 15 화, 16 수, 17 목, 18 금
        c = self._sent_conn(['overview:am:2026-12-16'])
        got = U.missed_am_days(c, date(2026, 12, 18), exclude=date(2026, 12, 18))
        self.assertEqual(got, [date(2026, 12, 15), date(2026, 12, 17)])

    def test_catchup_am_continues_after_one_day_fails(self):
        c = self._sent_conn(['overview:am:2026-12-15', 'overview:am:2026-12-18'])
        seen = []
        def fake_run(mode, d, dry, force, skip_empty=False):
            seen.append(d)
            return 1 if d == date(2026, 12, 16) else 0
        with mock.patch.object(U, 'run', side_effect=fake_run):
            code = U.catchup_am(False, date(2026, 12, 18), c=c)
        self.assertEqual((code, seen), (1, [date(2026, 12, 16), date(2026, 12, 17)]))

    def test_upcoming_calendar_failure_returns_code_1(self):
        c = self._sent_conn()
        with mock.patch.object(U, 'connect', return_value=c), \
                mock.patch.object(U, 'calendar_rows', return_value=([], 'failed')), \
                mock.patch.object(U, 'cal_fail_notice') as notice:
            self.assertEqual(U.upcoming(False, date(2026, 12, 18)), (1, []))
        notice.assert_called_once()

    def test_sa_items_retries_5xx(self):
        bad = mock.Mock(status_code=503)
        ok = mock.Mock(status_code=200, content=b'<rss><channel></channel></rss>')
        with mock.patch.object(U.requests, 'get', side_effect=[bad, ok]) as g, mock.patch.object(U.time, 'sleep'):
            self.assertEqual(U.sa_items('MU'), [])
        self.assertEqual(g.call_count, 2)


if __name__ == '__main__':
    unittest.main()
