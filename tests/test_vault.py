"""vault.py 시험: 속성 읽기·쓰기 왕복, 내 칸 보존, 자동 블록 교체, 노트 찾기 (임시 볼트)"""
import tempfile
import unittest
from pathlib import Path

import vault as V

CTX = {'date': '2026-12-10',
       'list': {'005930': {'c': '005930', 'n': '삼성전자', 'tier': 1, 'auto': 1, 'mc': 11880007, 'por': 1.94, 'w': '반도체', 'r3': 0.08, 'rel3': -0.1,
                           'sig': [{'d': '2026-12-03', 't': '외국인·기관 동반 순매수'}]},
                '000660': {'c': '000660', 'n': 'SK하이닉스', 'tier': 2, 'mc': 8000000}},
       'thesis': {}, 'alerts': {}, 'visits': {}, 'names': {}}


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.v = Path(self.tmp.name) / 'vault'
        self.v.mkdir()
        self._sf, V.stock_file = V.stock_file, (lambda c: {})

    def tearDown(self):
        V.stock_file = self._sf
        self.tmp.cleanup()

    def test_split_join_roundtrip_keeps_code_string(self):
        t = V.join({'code': '005930', 'name': '삼성전자', 'due': '2026-12-15', 'hist': ['a']}, '## 내 메모\n본문\n')
        self.assertIn('code: "005930"', t)
        fm, body = V.split(t)
        self.assertEqual((fm['code'], fm['due'], fm['hist']), ('005930', '2026-12-15', ['a']))
        self.assertEqual(body, '## 내 메모\n본문\n')
        self.assertEqual(V.split('---\ncode: 5930\ndue: 2026-12-15\n---\n')[0]['due'], '2026-12-15')   # 날짜 → 글자
        self.assertIsNone(V.split('---\n: [\n---\nx')[0])                                              # 깨진 속성

    def test_build_creates_only_tier1_and_keeps_mine(self):
        r = V.build(self.v, CTX, log=lambda *_: None)
        self.assertEqual(r['new'], 1)
        p = self.v / '종목' / '삼성전자 (005930).md'
        fm, body = V.read_note(p)
        self.assertEqual((fm['auto_tier'], fm['mcap']), (1, 11880007))
        # 내가 칸을 채우고 메모를 쓰고, 자동 칸을 고쳐 봐도
        p.write_text(V.join({**fm, 'status': '공부 중', 'why': 'HBM', 'mcap': 1}, body.replace('## 내 메모\n', '## 내 메모\n내 글\n')), encoding='utf-8')
        ctx = {**CTX, 'date': '2026-12-11'}
        V.build(self.v, ctx, log=lambda *_: None)
        fm, body = V.read_note(p)
        self.assertEqual((fm['status'], fm['why'], fm['mcap'], fm['updated']), ('공부 중', 'HBM', 11880007, '2026-12-11'))
        self.assertIn('내 글', body)
        self.assertEqual(body.count(V.A0), 1)
        self.assertIn('2026-12-11', body)

    def test_index_by_code_and_filename(self):
        (self.v / '종목').mkdir()
        (self.v / '종목' / '아무이름.md').write_text('---\ncode: "000660"\n---\n', encoding='utf-8')
        (self.v / '종목' / '직접 만든 (035720).md').write_text('---\nstatus: 공부 중\n---\n', encoding='utf-8')
        self.assertEqual(sorted(V.index(self.v)), ['000660', '035720'])

    def test_inbox_links(self):
        V.init(self.v)
        (self.v / '수집함' / '영상.md').write_text('---\ncode: ["005930"]\nurl: https://x\n---\n요약', encoding='utf-8')
        (self.v / '수집함' / '링크없음.md').write_text('---\ncode: "000660"\n---\n요약', encoding='utf-8')
        V.build(self.v, CTX, log=lambda *_: None)
        b = (self.v / '종목' / 'SK하이닉스 (000660).md').read_text(encoding='utf-8')   # 수집함에 코드가 붙어 노트가 생김
        self.assertIn('[[링크없음]] · 확인 필요', b)
        self.assertIn('[[영상]]', (self.v / '종목' / '삼성전자 (005930).md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
