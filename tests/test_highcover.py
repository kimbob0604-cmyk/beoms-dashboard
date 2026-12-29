"""신고가 커버 (public/js/highcover.js): 늦은 날수, 사유 상태, 확인 순서, 화면 글 규칙"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'public' / 'js' / 'highcover.js'


@unittest.skipUnless(shutil.which('node'), 'node 없음')
class HighCoverTest(unittest.TestCase):
    def run_js(self, expr):
        code = f"global.location={{hostname:'x'}};{JS.read_text(encoding='utf-8')};console.log(JSON.stringify({expr}))"
        r = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_lag_counts_weekdays_after_the_due_time(self):
        cases = [('2026-12-29', 'kr', '2026-12-30T16:29', 0), ('2026-12-29', 'kr', '2026-12-30T16:30', 1),
                 ('2026-12-25', 'kr', '2026-12-28T09:00', 0),                 # 금요일 자료를 월요일 아침에 본다
                 ('2026-12-28', 'us', '2026-12-30T07:39', 0), ('2026-12-28', 'us', '2026-12-30T07:40', 1),
                 ('2027-01-01', 'us', '2027-01-04T12:00', 0), ('2026-12-24', 'us', '2026-12-30T12:00', 3)]
        got = self.run_js('[' + ','.join(f"HighCover.lag('{d}','{m}',new Date('{t}:00+09:00'))" for d, m, t, _ in cases) + ']')
        self.assertEqual(got, [c[3] for c in cases])

    def test_order_skips_known_and_puts_high_axis_then_sector_then_size(self):
        rows = [{'c': 'a', 'ax': 'd60', 'w': 'X', 'tv': 900}, {'c': 'b', 'ax': 'd60', 'w': 'Y', 'tv': 5}, {'c': 'c', 'ax': 'w52', 'tv': 1},
                {'c': 'd', 'ax': 'hist', 'tv': None}, {'c': 'e', 'ax': 'w52', 'tv': 2}, {'c': 'k', 'ax': 'hist', 'tv': 9}]
        got = self.run_js(f"HighCover.order({json.dumps(rows)}, s => ({{k:['실적',''],e:['원인 미확인','']}})[s.c], new Set(['Y']), s => s.tv).map(x => x.s.c)")
        self.assertEqual(got, ['d', 'e', 'c', 'b', 'a'])
        self.assertEqual(self.run_js("[undefined,['원인 미확인',''],['실적','']].map(HighCover.state)"), ['none', 'unknown', 'known'])
        self.assertEqual(self.run_js("[['테마','','줄','연결'],['수급','','줄','수급'],['실적','','줄','확인']].map(HighCover.state)"), ['linked', 'flow', 'known'])

    def test_screen_text_rules(self):
        for f in (JS, ROOT / 'public' / 'css' / 'highcover.css', ROOT / 'build_highlog.py'):
            self.assertNotIn('\u00b7', f.read_text(encoding='utf-8'), f.name)
        for word in ('매수', '매도', '추천', '목표가'):
            self.assertNotIn(word, JS.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main(verbosity=1)
