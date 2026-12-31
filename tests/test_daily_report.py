"""장 마감 데일리: 신고가 이유 찾기(nh_reason), 연속일(daily_judge), 짧은 글(daily_tg), 슬랙 표기와 이어 올리기(daily_slack)"""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import daily_judge as J  # noqa: E402
import daily_slack as S  # noqa: E402
import daily_tg as T  # noqa: E402
import nh_reason as N  # noqa: E402

URL = 'https://news.example.com/a'


def ans(**k):
    return {'line': '유럽 공급계약 소식에 거래량 3배', 'cat': '수주와 계약', 'grade': '확인', 'ref': URL, 'kw': ['a·b'], **k}


class ReasonTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(N, 'slim', lambda ev: {'이름': ev['n'], '배수': 3.0})
        p.start()
        self.addCleanup(p.stop)
        self.ev = {'n': '가나 전자', 'refs': {}}

    def test_unknown_number_and_advice_are_refused(self):
        urls = {URL: '가나전자 공급계약'}
        self.assertEqual(N.check(ans(), self.ev, urls, '')[0]['grade'], '확인')
        self.assertIsNone(N.check(ans(line='공급계약 777억원 체결 소식'), self.ev, urls, '')[0])
        self.assertIsNotNone(N.check(ans(line='공급계약 777억원 체결 소식'), self.ev, urls, '계약금 777억원')[0])
        self.assertIsNone(N.check(ans(line='공급계약 소식으로 유망 종목'), self.ev, urls, '')[0])

    def test_grade_drops_when_source_is_not_about_the_stock_or_unknown(self):
        self.assertEqual(N.check(ans(), self.ev, {URL: '다른 회사 소식'}, '')[0]['grade'], '연결')
        r = N.check(ans(ref='https://made.up/x'), self.ev, {}, '')[0]
        self.assertEqual((r['grade'], r['url']), ('연결', ''))
        self.assertNotIn('\u00b7', json.dumps(r, ensure_ascii=False))

    def test_english_units_become_korean_units(self):
        text = 'sold 48.5 million units, a $1.4 billion deal and $140M'
        for line in ('4,850만 개 판매 소식', '14억 달러 규모 계약 소식', '1억 4,000만 달러 계약 소식'):
            self.assertIsNotNone(N.check(ans(line=line), self.ev, {}, text)[0], line)
        self.assertIsNone(N.check(ans(line='4,950만 개 판매 소식'), self.ev, {}, text)[0])

    def test_verify_reads_article_date(self):
        def page(day, name='가나전자'):
            body = f'<meta property="article:published_time" content="{day}T09:00:00">{name}' + ' ' * 600
            return lambda *a, **k: types.SimpleNamespace(text=body, encoding='utf-8', apparent_encoding='utf-8')
        r = {'grade': '확인', 'url': URL}
        go = lambda get: N.verify('2026-12-29', r, self.ev, get)  # noqa: E731
        self.assertEqual(go(page('2026-12-28'))['grade'], '확인')
        self.assertEqual(go(page('2026-12-01'))['grade'], '연결')          # 한 달 전 기사는 직접 재료로 치지 않는다
        self.assertEqual(go(page('2026-12-28', '다라'))['grade'], '연결')
        self.assertIsNone(go(page('2026-07-01')))                          # 다섯 달 전 기사는 버린다

        def blocked(*a, **k):
            raise OSError('403')
        self.assertEqual(go(blocked)['grade'], '연결')

    def test_every_stock_gets_a_line_even_when_model_fails(self):
        evs = {c: {'n': c, 'w': '', 'search': False, 'refs': {}} for c in 'ABC'}
        with mock.patch.object(N, 'fallback', lambda ev: {'line': '숫자로 쓴 줄', 'cat': '수급', 'grade': '수급', 'url': '', 'src': '', 'kw': []}), \
                mock.patch.object(N, 'ask', side_effect=RuntimeError('한도')), mock.patch.object(N.time, 'sleep'):
            out = N.solve('2026-12-29', evs, log=lambda *_: None)
        self.assertEqual({c: r['by'] for c, r in out.items()}, dict.fromkeys('ABC', 'rule'))

    def test_us_company_name_or_symbol(self):
        ev = {'n': 'Acme Widgets, Inc.', 'sym': 'ACW'}
        self.assertTrue(N.named(ev, 'Shares of Acme Widgets rose'))
        self.assertTrue(N.named(ev, 'Widget maker (NYSE: ACW) rose'))
        self.assertFalse(N.named(ev, 'Another company rose'))


class StreakTest(unittest.TestCase):
    def test_streak(self):
        self.assertEqual([J.streak(v) for v in ([-1, 2, 3], [1, -2], [5, 0, 5], [0])], [2, 1, 1, 0])

    def test_text_uses_counted_days_but_leaves_conditions(self):
        st = {'외국인 K200 선물': [3, '순매수']}
        self.assertEqual(J.fix_streak('외국인 선물 매수 4일째', st), '외국인 선물 매수 3일째')
        for s in ('외국인 선물 순매수면 4일째', '선물은 팔고 기관은 5일째'):
            self.assertEqual(J.fix_streak(s, st), s)


class FuturesUnitTest(unittest.TestCase):
    def test_naver_value_is_money_not_contracts(self):
        import sqlite3
        import daily_story as D
        c = sqlite3.connect(':memory:')
        c.execute('CREATE TABLE index_daily(code, date, frgn, close, prog)')
        c.executemany('INSERT INTO index_daily VALUES (?,?,?,?,0)', [('KOSPI', '2026-12-28', 5294, 5139), ('FUT', '2026-12-28', 2386, 778.7)])
        with mock.patch.object(D, 'tdays', lambda *a: ['2026-12-28']):
            row = D.futpos(c, '2026-12-28')['rows'][0]
        c.close()
        self.assertEqual(row['fut_eok'], 2386)
        self.assertAlmostEqual(row['fut'], 1214, delta=30)                 # 거래소 통계의 계약 수
        self.assertEqual(J.won('선물 +6,260계약(+1.26조), 공급계약 공시'), '선물 +6,260억, 공급계약 공시')


class MessageTest(unittest.TestCase):
    P = {'date': '2026-12-29', 'index': {k: {'close': 5238.44, 'change_pct': 1.93, 'frgn': -4162, 'org': -898, 'ind': 5238} for k in ('KOSPI', 'KOSDAQ')},
         'judge': {'brief': {'one': '배터리가 이끈 상승', 'why': [{'h': f'제목{i}', 't': '문장 <b>'} for i in range(3)],
                             'next': [{'what': '외국인', 'up': '사면', 'down': '팔면'}]}}}

    def test_one_short_message(self):
        rows = [{'c': str(i), 'n': f'종목{i}', 'ax': 'w52', 'ch': 5.0, 'vx': 3.0, 'cat': '테마', 'grade': '확인', 'line': '이유 한 줄'} for i in range(60)]
        m = T.message(self.P, rows)
        self.assertEqual(len(m), 1)
        self.assertLess(len(m[0]), 1800)
        self.assertNotRegex(m[0], '[\u00b7→]')
        self.assertIn('문장 &lt;b&gt;', m[0])
        self.assertEqual(m[0].count('이유 한 줄'), 6)
        self.assertNotIn('아래 PDF', T.message(self.P, [], has_pdf=False)[0])
        self.assertIn('다음 거래일 확인할 숫자', m[0])
        self.assertIn('1/4(월) 확인할 숫자', T.message({**self.P, 'next_day': '2027-01-04'}, [])[0])
        self.assertIn('내일 확인할 숫자', T.message({**self.P, 'next_day': '2026-12-30'}, [])[0])


class SlackTest(unittest.TestCase):
    def test_markup(self):
        self.assertEqual(S.mrkdwn('<b>가 </b>\n<a href="https://x.y/z">링크</a> <i>주</i>'), '*가*\n<https://x.y/z|링크> _주_')

    def test_resumes_files_without_second_message(self):
        with tempfile.TemporaryDirectory() as t:
            out, calls = Path(t), []

            class E(Exception):
                pass
            fail = {'b.png'}

            def upload(tok, cid, p, thread=None):
                if p.name in fail:
                    raise E('끊김')
                calls.append(p.name)
            sn = types.SimpleNamespace(load_conf=lambda: {'bot_token': 't', 'channels': {'market': {'id': 'C'}}}, guard_files=lambda x: x, upload=upload,
                                       call=lambda m, *a, **k: calls.append(m) or {'ts': '1'})
            a = ('2026-12-29', '글', [out / 'a.png', out / 'b.png'], out / 'r.pdf', out)
            with self.assertRaises(E):
                S.post(sn, *a)
            fail.clear()
            self.assertEqual([S.post(sn, *a), S.post(sn, *a)], [0, 0])
            self.assertEqual(calls, ['chat.postMessage', 'r.pdf', 'a.png', 'conversations.replies', 'b.png'])

    def slack(self, down):
        """진짜처럼 글과 파일을 쌓는 가짜 슬랙. down = 끊길 차례 [(하는 일, 끊기기 전에 올라갔나)]"""
        class E(Exception):
            pass
        ch = {'msgs': [], 'files': []}

        def hit(what, do):
            if down and down[0][0] == what:
                landed = down.pop(0)[1]
                if landed:
                    do()
                raise E(f'{what}: 연결 실패 (URLError)')
            do()

        def call(m, tok, body, as_json=True):
            if m == 'chat.postMessage':
                hit('글', lambda: ch['msgs'].append({'ts': str(len(ch['msgs']) + 1), 'text': body['text'], 'bot_id': 'B'}))
                return {'ts': ch['msgs'][-1]['ts']}
            return {'messages': ch['msgs'] if m == 'conversations.history' else [{'files': [{'name': x} for x in ch['files']]}]}
        return ch, types.SimpleNamespace(SlackError=E, load_conf=lambda: {'bot_token': 't', 'channels': {'market': {'id': 'C'}}}, guard_files=lambda x: x,
                                         call=call, upload=lambda tok, cid, p, thread=None: hit('파일', lambda: ch['files'].append(p.name)))

    def retry(self, down, **k):
        ch, sn = self.slack(down)
        waits = []
        with tempfile.TemporaryDirectory() as t:
            out = Path(t)
            rc = S.post_retry(sn, '2026-12-30', '*12/30(수) 장 마감*\n글', [out / 'a.png'], out / 'r.pdf', out, sleep=waits.append, **k)
        return rc, waits, len(ch['msgs']), ch['files']

    def test_retries_after_drop_without_duplicates(self):
        self.assertEqual(self.retry([('글', False)]), (0, [60], 1, ['r.pdf', 'a.png']))                       # 12/30 에 난 일
        self.assertEqual(self.retry([('글', True), ('파일', True), ('파일', False)]), (0, [60, 120, 300], 1, ['r.pdf', 'a.png']))   # 올라갔는데 답만 끊김
        self.assertEqual(self.retry([('글', True)], force=True), (0, [60], 1, ['r.pdf', 'a.png']))

    def test_gives_up_and_does_not_retry_refusals(self):
        with self.assertRaisesRegex(Exception, '연결 실패'):
            self.retry([('글', False)] * 9)
        ch, sn = self.slack([])
        sn.call = mock.Mock(side_effect=sn.SlackError('chat.postMessage: channel_not_found'))
        with tempfile.TemporaryDirectory() as t, self.assertRaises(sn.SlackError):
            S.post_retry(sn, '2026-12-30', '글', [], None, Path(t), sleep=self.fail)

    def test_no_channel_is_quiet(self):
        sn = types.SimpleNamespace(load_conf=lambda: {'bot_token': 't', 'channels': {}})
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(S.post(sn, '2026-12-29', '글', [], None, Path(t)), 0)


if __name__ == '__main__':
    unittest.main(verbosity=1)
