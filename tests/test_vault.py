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


class ListNotesLinkTest(unittest.TestCase):
    """2단계: 노트 내 칸 ↔ list_notes(공부 리스트)·thesis_watch(논지)"""
    def setUp(self):
        import list_notes as LN
        self.LN = LN
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.v = d / 'vault'
        V.init(self.v)
        self.old = (V.VAULT, LN.FILE, LN._DEFAULT)
        V.VAULT = self.v
        LN.FILE = LN._DEFAULT = d / 'list_notes.json'

    def tearDown(self):
        V.VAULT, self.LN.FILE, self.LN._DEFAULT = self.old
        self.tmp.cleanup()

    def test_note_to_list_notes_and_back(self):
        p = self.v / '종목' / '삼성전자 (005930).md'
        p.write_text('---\ncode: "005930"\nstatus: 공부 중\ntier: 2\nwhy: HBM\ndue: 2026-12-15\nnext: IR 문의\nmcap: 1\n---\n## 내 메모\n글\n', encoding='utf-8')
        (self.v / '종목' / '자동만 (000660).md').write_text('---\ncode: "000660"\nauto_tier: 1\n---\n', encoding='utf-8')
        (self.v / '종목' / '틀림 (035720).md').write_text('---\ncode: "035720"\nstatus: 보는중\nwhy: 오타\n---\n', encoding='utf-8')
        warns = []
        n = V.read_mine(warn=warns.append)
        self.assertEqual(sorted(n), ['005930', '035720'])                     # 자동 칸만 있는 노트는 메모 아님
        self.assertEqual((n['005930']['tier'], n['005930']['due'], n['005930']['why']), (2, '2026-12-15', 'HBM'))
        self.assertEqual((n['035720']['status'], len(warns)), ('공부 전', 1))   # 틀린 상태는 빼고 알림
        self.assertEqual(self.LN.load(), {**n, '035720': self.LN.load()['035720']})
        self.assertTrue(self.LN.FILE.exists())                                 # JSON 사본도 씀
        # 명령줄(done)로 끝내면 노트의 next·due 가 비고 hist 한 줄
        self.assertEqual(self.LN.main(['done', '005930', '통화함']), 0)
        fm, body = V.read_note(p)
        self.assertNotIn('due', fm)
        self.assertEqual(len(fm['hist']), 1)
        self.assertTrue(fm['hist'][0].endswith('IR 문의 · 통화함'))
        self.assertIn('글', body)
        self.assertEqual(fm['mcap'], 1)                                         # 다른 칸은 그대로
        # 화면 칸으로 새 종목 메모 → 노트가 생김, rm → 공부 리스트 칸만 비움
        notes = self.LN.load()
        self.LN.put(notes, '000660', {'why': '수출', 'status': '공부 중'})
        self.LN.save(notes)
        self.assertEqual(V.read_note(self.v / '종목' / '자동만 (000660).md')[0]['why'], '수출')
        self.assertEqual(self.LN.main(['rm', '005930']), 0)
        fm, _ = V.read_note(p)
        self.assertNotIn('status', fm)
        self.assertEqual(fm['code'], '005930')

    def test_thesis_overlay(self):
        (self.v / '종목' / 'a (000660).md').write_text('---\ncode: "000660"\nthesis: HBM 점유율\nbase_year: 2027\n---\n', encoding='utf-8')
        w = V.thesis_overlay({'stocks': {'000660': {'status': '예시·검수 전', 'thesis': '예시', 'charts': [{'k': 'op_est'}]}}})
        r = w['stocks']['000660']
        self.assertEqual((r['thesis'], r['base_year'], r['status'], r['charts']), ('HBM 점유율', 2027, '공부 중', [{'k': 'op_est'}]))


class JournalTest(unittest.TestCase):
    def test_journal_keeps_my_part(self):
        with tempfile.TemporaryDirectory() as d:
            v = Path(d)
            V.init(v)
            (v / '종목' / '삼성전자 (005930).md').write_text('---\ncode: "005930"\nnext: IR\ndue: 2026-12-01\n---\n', encoding='utf-8')
            ctx = {**CTX, 'list': {'005930': {**CTX['list']['005930'], 'sig': [{'d': '2026-12-10', 't': '52주 신고가'}]}},
                   'visits': {'005930': {'notes': [{'d': '2026-12-10', 't': '탐방', 'rooms': ['방'], 'link': 'https://t.me/x/1'}]}}}
            p = V.journal(v, ctx)
            t = p.read_text(encoding='utf-8')
            for want in ('2026-12-01 [[삼성전자 (005930)]] — IR', '[[삼성전자 (005930)]] 52주 신고가', '[탐방](https://t.me/x/1)'):
                self.assertIn(want, t)
            self.assertLess(t.index(V.A1), t.index('## 내 판단'))
            p.write_text(t.replace('## 내 판단\n', '## 내 판단\n오늘은 관망\n'), encoding='utf-8')
            V.journal(v, {**ctx, 'visits': {}})
            t = p.read_text(encoding='utf-8')
            self.assertIn('오늘은 관망', t)
            self.assertNotIn('t.me/x/1', t)


class AsideTest(unittest.TestCase):
    def test_inbox_check_and_watch(self):
        with tempfile.TemporaryDirectory() as d:
            v = Path(d)
            V.init(v)
            self.assertIn('## 어사이드', (v / '_사용법.md').read_text(encoding='utf-8'))
            ib = v / '수집함'
            (ib / 'a.md').write_text('---\ncode: "005930"\nkind: 영상\nurl: https://y/1\n---\n', encoding='utf-8')
            (ib / 'b.md').write_text('---\ncode: "005930"\nkind: 유튜브\nurl: https://y/1\n---\n', encoding='utf-8')
            (ib / 'c.md').write_text('---\nkind: IR\n---\n', encoding='utf-8')
            (ib / 'd.md').write_text('속성 없음', encoding='utf-8')
            probs = dict.fromkeys(f'{f}:{w}' for f, w in V.inbox_check(v))
            got = ' | '.join(probs)
            for want in ('b.md:같은 주소', "b.md:종류 '유튜브'", 'c.md:종목 코드 없음', 'c.md:원문 주소 없음', 'd.md:속성 없음'):
                self.assertIn(want, got)
            self.assertFalse([k for k in probs if k.startswith('a.md:')])
            (v / '종목' / 'x (000660).md').write_text('---\ncode: "000660"\nstatus: 보유\n---\n', encoding='utf-8')
            self.assertEqual(V.watch_list(v, CTX)[:2], ['000660', '005930'])     # 내 종목 먼저, 그다음 1티어
            self.assertIn('- 삼성전자 (005930)', V.write_watch(v, CTX).read_text(encoding='utf-8'))


class PullTest(unittest.TestCase):
    def test_pull_moves_and_dedupes(self):
        with tempfile.TemporaryDirectory() as d:
            v, drop = Path(d) / 'v', Path(d) / 'drop'
            V.init(v)
            drop.mkdir()
            (v / '수집함' / '있던 것.md').write_text('---\nurl: https://a/1\n---\n', encoding='utf-8')
            (drop / '같은 주소.md').write_text('---\ncode: "192820"\nurl: https://a/1\n---\n', encoding='utf-8')
            (drop / '새 자료.md').write_text('---\ncode: "192820"\nurl: https://a/2\n---\n요약', encoding='utf-8')
            (drop / '있던 것.md').write_text('---\ncode: "192820"\nurl: https://a/3\n---\n', encoding='utf-8')
            moved = V.pull(v, drop, log=lambda *_: None)
            self.assertEqual(sorted(moved), ['새 자료.md', '있던 것 (2).md'])     # 이름이 겹치면 번호를 붙임
            self.assertEqual(list(drop.glob('*.md')), [])                         # 떨굼 폴더는 비움(같은 주소는 버림)
            self.assertEqual(V.pull(v, Path(d) / 'none', log=lambda *_: None), [])


if __name__ == '__main__':
    unittest.main()
