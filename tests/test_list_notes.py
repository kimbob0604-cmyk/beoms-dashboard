import json
import tempfile
import unittest
from pathlib import Path

import list_notes as LN


class Notes(unittest.TestCase):
    def test_put_and_clear(self):
        n = {}
        a = LN.put(n, '005930', {'why': 'HBM', 'ask': '증설', 'next': 'IR 문의', 'due': '2026-12-15', 'tier': 1}, '2026-12-08')
        self.assertEqual((a['why'], a['status'], a['tier'], a['upd']), ('HBM', '공부 전', 1, '2026-12-08'))
        LN.put(n, '005930', {'why': '', 'tier': 0, 'status': '보유'}, '2026-12-09')
        self.assertNotIn('why', n['005930'])
        self.assertNotIn('tier', n['005930'])
        self.assertEqual(n['005930']['ask'], '증설')                  # 주지 않은 항목은 그대로
        self.assertEqual(n['005930']['status'], '보유')

    def test_validation(self):
        for bad in ({'status': '모름'}, {'tier': 4}, {'due': '12/15'}, {'due': '2026-13-40'}, {'why': 'x' * 700}):
            with self.assertRaises(ValueError):
                LN.put({}, '005930', bad)
        with self.assertRaises(ValueError):
            LN.put({}, '5930', {})
        self.assertEqual(LN.norm_code(' 0126z0 '), '0126Z0')

    def test_unknown_fields_ignored(self):
        n = LN.put({}, '005930', {'why': 'a', '__proto__': 'x', 'hist': ['조작']})
        self.assertNotIn('hist', n)
        self.assertNotIn('__proto__', n)

    def test_done_moves_to_hist(self):
        n = {}
        LN.put(n, '005930', {'next': 'IR 문의', 'due': '2026-12-10'})
        LN.done(n, '005930', '전화함', '2026-12-11')
        s = n['005930']
        self.assertNotIn('next', s)
        self.assertNotIn('due', s)
        self.assertEqual(s['hist'], [{'d': '2026-12-11', 'due': '2026-12-10', 't': 'IR 문의', 'memo': '전화함'}])
        with self.assertRaises(ValueError):
            LN.done(n, '005930')                                       # 끝낼 게 없음
        with self.assertRaises(KeyError):
            LN.done(n, '000660')

    def test_due_list(self):
        n = {}
        LN.put(n, '000001', {'next': 'a', 'due': '2026-12-08'})
        LN.put(n, '000002', {'next': 'b', 'due': '2026-12-01'})
        LN.put(n, '000003', {'next': 'c', 'due': '2026-12-20'})
        LN.put(n, '000004', {'next': 'd', 'due': '2026-12-01', 'status': '제외'})
        self.assertEqual([c for c, _ in LN.due_list(n, '2026-12-08')], ['000002', '000001'])

    def test_save_load_roundtrip_only_that_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / '.private' / 'list_notes.json'
            LN.save({'005930': {'why': '가', 'status': '공부 중'}}, p)
            self.assertEqual(LN.load(p)['005930']['why'], '가')
            self.assertEqual([f.name for f in p.parent.iterdir()], ['list_notes.json'])     # 임시 파일이 남지 않는다
            self.assertEqual(LN.load(Path(d) / 'none.json'), {})
            p.write_text('깨진 파일')
            self.assertEqual(LN.load(p), {})

    def test_cli_add_list_done_rm(self):
        with tempfile.TemporaryDirectory() as d:
            old = LN.FILE
            LN.FILE = Path(d) / 'n.json'
            try:
                self.assertEqual(LN.main(['add', '005930', '--why', '이유', '--next', '2026-12-15', '--status', '공부 중']), 0)
                n = LN.load()['005930']
                self.assertEqual((n['due'], n['why']), ('2026-12-15', '이유'))
                self.assertNotIn('next', n)                             # 날짜만 주면 날짜 칸으로
                self.assertEqual(LN.main(['add', '005930', '--next', '문의', '--tier', '2']), 0)
                self.assertEqual(LN.load()['005930']['tier'], 2)
                self.assertEqual(LN.main(['done', '005930', '끝']), 0)
                self.assertEqual(len(LN.load()['005930']['hist']), 1)
                self.assertEqual(LN.main(['add', 'abc']), 2)            # 잘못된 코드는 오류 코드
                self.assertEqual(LN.main(['rm', '005930']), 0)
                self.assertEqual(LN.load(), {})
                self.assertEqual(json.loads(LN.FILE.read_text())['v'], 1)
            finally:
                LN.FILE = old


if __name__ == '__main__':
    unittest.main()
