"""정리 시각은 보는 사람의 시간대와 상관없이 서울 시각: public/js/util.js 의 U.timeLabel 을 시간대별 노드로 돌려 본다."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZONES = ['Asia/Seoul', 'America/Los_Angeles', 'UTC']
CASES = [
    ('2026-12-17T02:10:19+09:00', '12/17(목) 02:10'),
    ('2026-12-16T17:10:19Z', '12/17(목) 02:10'),
    ('2026-12-16T17:10:19.071406Z', '12/17(목) 02:10'),   # etf_flow.json 모양
    ('2026-12-16T17:10:19+00:00', '12/17(목) 02:10'),     # rebal.json 모양
    ('2026-12-16T09:10:19-08:00', '12/17(목) 02:10'),
    ('2026-12-17T02:10:19', '12/17(목) 02:10'),           # 표기 없는 값은 한국 벽시계
    ('2026-12-17 02:10', '12/17(목) 02:10'),
    ('2026-12-31T23:30:00Z', '1/1(금) 08:30'),            # 해가 넘어간다
    ('2026-03-08T02:30:00', '3/8(일) 02:30'),             # 미국 서머타임에는 없는 시각
    ('', '–'),
    (None, '–'),
]


@unittest.skipUnless(shutil.which('node'), 'node 없음')
class SeoulTimeLabel(unittest.TestCase):
    def test_same_label_in_every_zone(self):
        js = (ROOT / 'public' / 'js' / 'util.js').read_text(encoding='utf-8')
        body = js[js.index('    timeLabel(ts) {'):js.index('    // 억 단위 값')]   # 화면 객체 없이 이 함수만 돌린다
        code = ("const DOW = '일월화수목금토';\n"
                f'const U = {{\n{body}}};\n'
                'console.log(JSON.stringify({ zone: Intl.DateTimeFormat().resolvedOptions().timeZone, '
                f'out: {json.dumps([c for c, _ in CASES])}.map(t => U.timeLabel(t)) }}));')
        for zone in ZONES:
            with self.subTest(zone=zone):
                r = json.loads(subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True,
                                              env={**os.environ, 'TZ': zone}).stdout)
                self.assertEqual(r['zone'], zone)                 # TZ 가 실제로 먹었는지
                self.assertEqual(r['out'], [want for _, want in CASES])


if __name__ == '__main__':
    unittest.main()
