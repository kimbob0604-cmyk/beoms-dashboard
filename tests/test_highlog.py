"""신고가 사유와 미장 장부 (build_highlog.py): 중복 제거, 사유 보호, 실패 때 직전 값 유지, 비공개"""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_highlog as H  # noqa: E402

NOW = datetime(2026, 12, 30, 7, 10, tzinfo=H.KST)


def item(sym, cat=H.UNKNOWN, w52=False, **kw):
    return {'symbol': sym, 'name': sym + ' Inc', 'sector': 'Tech', 'is52WeekHigh': w52, 'is50DayHigh': True,
            'price': 10.0, 'changePct': 1.5, 'reasonCategory': cat, **kw}


def raw(items, d='2026-12-29', at='2026-12-30T06:00:00+09:00', market='us'):
    return {'schemaVersion': 1, 'market': market, 'tradingDate': d, 'generatedAt': at, 'source': 'Finviz', 'items': items}


class HighLogTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.conn = H.connect(self.dir / 'h.db')
        self.addCleanup(self.conn.close)

    def put(self, body, market='us', now=NOW):
        p = self.dir / H.FILES[market]
        p.write_text(body if isinstance(body, str) else json.dumps(body), encoding='utf-8')
        return H.ingest(self.conn, market, p, now)

    def out(self, rel):
        H.export(self.conn, self.dir / 'data')
        return json.loads((self.dir / 'data' / rel).read_text(encoding='utf-8'))

    def test_accumulates_days_and_same_file_twice_is_one_day(self):
        a = raw([item('A', w52=True), item('B')], d='2026-12-28', at='2026-12-29T06:00:00+09:00')
        self.assertEqual([self.put(a), self.put(a), self.put(raw([item('A')]))], ['', '', ''])
        self.assertEqual(self.out('high_status.json')['us']['dates'], ['2026-12-29', '2026-12-28'])
        d = self.out('high_us/2026-12-29.json')
        self.assertEqual([(x['c'], x['ax'], x['n20']) for x in d['items']], [('A', 'd50', 2)])
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM item').fetchone()[0], 3)

    def test_duplicate_symbol_keeps_higher_axis(self):
        self.put(raw([item('A'), item('A', w52=True), item('A')]))
        self.assertEqual([x['ax'] for x in self.out('high_us/2026-12-29.json')['items']], ['w52'])

    def test_unknown_does_not_erase_known_reason(self):
        self.put(raw([item('A', '실적', reasonUrl='https://x.com/a'), item('B')]))
        self.put(raw([item('A'), item('B', '수급')], at='2026-12-30T06:30:00+09:00'))
        got = {x['c']: (x['cat'], x['url']) for x in self.out('high_us/2026-12-29.json')['items']}
        self.assertEqual(got, {'A': ('실적', 'https://x.com/a'), 'B': ('수급', '')})
        self.assertEqual(self.conn.execute("SELECT cat FROM reason_log WHERE code = 'B'").fetchall(), [(H.UNKNOWN,), ('수급',)])

    def test_older_copy_of_same_day_is_ignored(self):
        self.put(raw([item('A', '실적')], at='2026-12-30T06:30:00+09:00'))
        self.assertEqual(self.put(raw([item('B')])), '')
        self.assertEqual([x['c'] for x in self.out('high_us/2026-12-29.json')['items']], ['A'])

    def test_failures_keep_last_value_and_last_success(self):
        self.put(raw([item(c) for c in 'ABCD']))
        good, ok_at = self.out('high_us/2026-12-29.json'), self.out('high_status.json')['us']['last_ok']
        later = datetime(2026, 12, 30, 12, 10, tzinfo=H.KST)
        no_code = item('A'); no_code['symbol'] = ''
        cases = {'깨진 파일': '{"schema', '빈 목록': raw([]), '다른 시장': raw([item('A')], market='kr'), '빈 코드': raw([no_code]),
                 '미래': raw([item('A')], d='2026-12-31'), '주말': raw([item('A')], d='2026-12-27'), '목록 아님': [1], '줄이 글자': raw(['A']),
                 '덜 받음': raw([item('A')], at='2026-12-30T06:30:00+09:00')}
        for name, body in cases.items():
            with self.subTest(name):
                self.assertTrue(self.put(body, now=later))
                st = self.out('high_status.json')['us']
                self.assertEqual((st['ok'], st['last_ok'], st['dates']), (False, ok_at, ['2026-12-29']))
                self.assertEqual(self.out('high_us/2026-12-29.json'), good)
        (self.dir / H.FILES['us']).unlink()
        self.assertEqual(H.ingest(self.conn, 'us', self.dir / H.FILES['us'], later), '파일이 없음')

    def test_kr_file_is_optional_until_first_seen(self):
        p = self.dir / H.FILES['kr']
        self.assertEqual(H.ingest(self.conn, 'kr', p, NOW), '')
        self.assertIsNone(self.out('high_status.json')['kr'])
        x = item('005930', '수주와 계약', reasonUrl='javascript:alert(1)')
        self.assertEqual(self.put(raw([x, item('000660')], market='kr'), 'kr'), '')
        self.assertEqual(self.out('high_reason/2026-12-29.json')['r'], {'005930': ['수주와 계약', '', '', '', ''], '000660': [H.UNKNOWN, '', '', '', '']})
        p.unlink()
        self.assertEqual(H.ingest(self.conn, 'kr', p, NOW), '파일이 없음')

    def test_own_kr_reasons_do_not_count_as_a_received_file(self):
        """nh_reason.py 가 이유를 적은 뒤에도, 내보낸 적 없는 파일은 실패가 아니다 (2026-12-30 아침 작업이 이것으로 실패 처리됨)"""
        why = {'line': 'x', 'cat': '실적', 'grade': '확인', 'url': '', 'src': '', 'kw': [], 'by': 'rule'}
        H.put_kr_day(self.conn, '2026-12-29', '', [{'c': '005930', 'n': '삼성전자'}])
        H.put_reasons(self.conn, 'kr', '2026-12-29', {'005930': why})
        self.conn.execute("UPDATE run SET ok = 0, error = '파일이 없음' WHERE market = 'kr'")
        self.assertEqual(H.ingest(self.conn, 'kr', self.dir / H.FILES['kr'], NOW), '')
        self.assertTrue(self.out('high_status.json')['kr']['ok'])

    def test_not_published(self):
        import publish
        listed = {*publish.DATED, *publish.CURRENT, *publish.FILES, *publish.RENAMED}
        self.assertFalse([x for x in listed if x.startswith(('high_us', 'high_reason', 'high_status'))])


if __name__ == '__main__':
    unittest.main(verbosity=1)
