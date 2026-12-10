import sqlite3
import tempfile
import unittest
from pathlib import Path

import list_bot as B


def stock(c, auto, chg=None, was=None, mc=20000, sig=None):
    return {'c': c, 'n': f'종목{c}', 'mc': mc, 'auto': auto, 'tier': auto, 'chg': chg, 'was': was,
            'sig': sig or [{'k': 'high', 'g': 'px', 'd': '2026-12-07', 't': '52주 신고가'}], 'warn': []}


DATA = {'date': '2026-12-07', 'stocks': [
    stock('A', 1, 'new', None, 90000), stock('B', 1, 'up', 2, 50000), stock('C', 1), stock('D', 2, 'up', 3),
    stock('E', 2, 'new'), stock('F', 3, 'up', None), stock('G', 1, 'down', 0)]}


class Bot(unittest.TestCase):
    def test_pick_uses_auto_tier(self):
        g = B.pick(DATA)
        self.assertEqual([r['c'] for r in g['new1']], ['A', 'B'])        # 시총 순, 변화 없는 C·새로 2티어 E 제외
        self.assertEqual([r['c'] for r in g['up2']], ['D'])

    def test_pinned_tier_does_not_trigger(self):
        d = {'date': '2026-12-07', 'stocks': [dict(stock('A', 3, 'up', None), tier=1, pin=1)]}
        self.assertEqual(B.pick(d), {'new1': [], 'up2': []})

    def test_compose_sections_and_due(self):
        notes = {'A': {'status': '공부 중', 'next': 'IR 문의 <전화>', 'due': '2026-12-06', 'why': '이유'},
                 'Z': {'status': '제외', 'next': 'x', 'due': '2026-12-01'}, 'D': {'next': '내일', 'due': '2026-12-09'}}
        text, keys = B.compose(DATA, notes, '2026-12-08')
        self.assertIn('새로 1티어</b> (2)', text)
        self.assertIn('2티어로 승급</b> (1)', text)
        self.assertIn('다음 행동 날짜</b> (1)', text)
        self.assertIn('IR 문의 &lt;전화&gt;', text)                          # HTML 이스케이프
        self.assertIn('2일 지남', text)
        self.assertNotIn('내일', text)
        self.assertEqual(sorted(keys), ['due:A:2026-12-06:2026-12-08', 't1:A:2026-12-07', 't1:B:2026-12-07', 'up:D:2026-12-07'])
        self.assertLessEqual(len(text), B.LIMIT)

    def test_sent_keys_are_skipped_and_nothing_means_none(self):
        _, keys = B.compose(DATA, {}, '2026-12-08')
        text, k2 = B.compose(DATA, {}, '2026-12-08', set(keys))
        self.assertIsNone(text)
        self.assertEqual(k2, [])
        self.assertEqual(B.compose({'date': '2026-12-07', 'stocks': [stock('C', 1)]}, {}, '2026-12-08'), (None, []))

    def test_overflow_is_trimmed(self):
        d = {'date': '2026-12-07', 'stocks': [stock(f'{i:06d}', 1, 'new', None, 1000 + i) for i in range(20)]}
        text, keys = B.compose(d, {}, '2026-12-08')
        self.assertIn('외 12종목', text)
        self.assertEqual(len(keys), 20)

    def test_sent_book(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / 'list.db'
            self.assertEqual(B.load_sent(p), set())
            sqlite3.connect(p).close()
            self.assertEqual(B.load_sent(p), set())
            B.mark_sent(['a', 'b'], p)
            B.mark_sent(['b', 'c'], p)
            self.assertEqual(B.load_sent(p), {'a', 'b', 'c'})


if __name__ == '__main__':
    unittest.main()
