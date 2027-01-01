"""종목 터미널 계산: public/js/terminal-data.js·terminal-state.js 를 노드로 돌려 기준일 자르기·목표가·중복 제거·주소 읽기를 확인한다. 자료는 지어낸 값."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'public' / 'js'
sys.path.insert(0, str(ROOT))
import publish  # noqa: E402


def run(expr):
    src = (JS / 'terminal-data.js').read_text(encoding='utf-8') + (JS / 'terminal-state.js').read_text(encoding='utf-8')
    r = subprocess.run(['node', '-e', f'{src}\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


CHART = '{d:[20260102,20260105,20260106],o:[10,11,12],h:[12,12,13],l:[9,10,11],c:[10,11,12],v:[1,2,3]}'
REPS = ("[{id:3,d:'2026-03-10',b:'가',g:300,pg:200},{id:2,d:'2026-03-01',b:'나',g:100,pg:150},"
        "{id:1,d:'2026-02-01',b:'가',g:200,pg:200}]")


@unittest.skipUnless(shutil.which('node'), 'node 없음')
class TerminalData(unittest.TestCase):
    def test_chart_is_cut_at_the_day(self):
        self.assertEqual(run(f"TData.cutChart({CHART},'2026-01-05').c"), [10, 11])
        self.assertEqual(run(f"TData.cutChart({CHART},'2026-01-04').c"), [10])      # 휴장일이면 직전 거래일
        self.assertIsNone(run(f"TData.cutChart({CHART},'2025-12-31')"))

    def test_past_price_ignores_live_quote(self):
        q = "{d:'2026-01-07',t:'2026-01-07T10:00:00',p:99,ch:5}"
        past = run(f"TData.price(TData.cutChart({CHART},'2026-01-05'),{q},'2026-01-05',2)")
        self.assertEqual((past['p'], past['day'], past['live'], past['mc']), (11, '2026-01-05', False, 22))
        now = run(f"TData.price(TData.cutChart({CHART},null),{q},null,2)")
        self.assertEqual((now['p'], now['day'], now['live']), (99, '2026-01-07', True))

    def test_targets_use_last_goal_per_broker(self):
        self.assertEqual(run(f'TData.targets({REPS},null)'), {'avg': 200, 'hi': 300, 'lo': 100, 'n': 2, 'up': 1, 'dn': 1})
        self.assertEqual(run(f"TData.targets({REPS},'2026-02-15')")['avg'], 200)   # 뒤에 나온 목표가는 모른다
        self.assertIsNone(run(f"TData.targets({REPS},'2026-01-15')"))

    def test_growth_rate_is_words_when_base_is_not_positive(self):
        self.assertEqual([run(f'TData.yoy({a},{b}).k') for a, b in [(-5, 3), (-5, -9), (-5, -2), (5, -1), (5, 10), ('null', 1)]],
                         ['turn', 'wider', 'narrow', 'loss', 'pct', 'none'])

    def test_quarter_appears_only_after_filing(self):
        f = "{q:['2025-12-31','2026-03-31'],ql:['4Q25','1Q26'],rev:[10,20],op:[1,0],rep:{'2025-12-31':'20260310000001','2026-03-31':'20260515000001'}}"
        self.assertEqual([x['q'] for x in run(f"TData.quarters({f},'2026-04-01')")], ['4Q25'])
        self.assertEqual(run(f'TData.quarters({f},null)')[-1]['op'], 0)             # 0 은 없는 값이 아니다

    def test_events_drop_duplicates_future_and_foreign_links(self):
        d = "[{no:'1',k:'biz',t:'[기재정정]가',date:'2026-03-02'},{no:'1',k:'biz',t:'가',date:'2026-03-02'},{no:'2',k:'biz',t:'나',date:'2026-04-01'}]"
        es = run(f"TData.events({d},{REPS},'2026-03-05')")
        self.assertEqual([e['id'] for e in es], ['d1', 'n2', 'n1'])
        self.assertTrue(es[0]['fx'])
        self.assertEqual(run("[TData.allow('javascript:alert(1)'),TData.allow('https://evil.test/a'),TData.allow('http://t.me/a')]"), [None] * 3)
        self.assertIsNotNone(run("TData.allow('https://dart.fss.or.kr/a')"))

    def test_day_pick_and_cumulative_flow(self):
        self.assertEqual(run("TData.pickDay(['2026-01-06','2026-01-02'],'2026-01-05')")['day'], '2026-01-02')
        self.assertIsNone(run("TData.pickDay(['2026-01-06'],'2026-01-05')")['day'])
        r = run("TData.cumFlow([['2026-01-06',5,null,1],['2026-01-05',-2,3,0]],[20260102,20260105,20260106],null)")
        self.assertEqual((r['f'], r['o']), ([None, -2, 3], [None, 3, None]))

    def test_url_keeps_leading_zeros_and_letters(self):
        p = lambda q: run(f"TState.parse({json.dumps(q)},'2026-12-31')")
        self.assertEqual(p('?code=005930&asof=2026-11-02')['asof'], '2026-11-02')
        self.assertEqual(p('?code=0001a0')['code'], '0001A0')
        self.assertTrue(p('?code=59')['badCode'])
        self.assertIsNone(p('?code=005930&asof=2026-02-30')['asof'])
        self.assertIsNone(p('?code=005930&asof=2027-03-01')['asof'])


class TerminalPublish(unittest.TestCase):
    def test_css_stays_inside_the_terminal(self):
        css = re.sub(r'/\*.*?\*/', '', (ROOT / 'public' / 'css' / 'terminal.css').read_text(encoding='utf-8'), flags=re.S)
        for sel in re.findall(r'([^{}]+)\{', css):
            for s in sel.split(','):
                s = s.strip()
                if s and not s.startswith('@') and 'min-width' not in s and 'max-width' not in s:
                    self.assertTrue(s.startswith(('.term', 'body.t-lock')), s)

    def test_assets_are_stamped_and_held_pages_dropped(self):
        """배포 예행연습: 임시 폴더에서 자산 버전과 보류만 돌린다 (푸시 없음)"""
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / 'site'
            shutil.copytree(ROOT / 'public', out, ignore=shutil.ignore_patterns('data', 'figs', 'logos'))
            publish.apply_hold(out, publish.held())
            html = (out / 'terminal.html').read_text(encoding='utf-8')
            publish.stamp_assets(out)
            one = (out / 'terminal.html').read_text(encoding='utf-8')
            self.assertEqual(len(re.findall(r'js/terminal-\w+\.js\?v=[0-9a-f]{8}', one)), 8)
            self.assertIn('css/terminal.css?v=', one)
            (out / 'terminal.html').write_text(html, encoding='utf-8')
            with (out / 'js' / 'terminal-main.js').open('a') as f:
                f.write('\n// 바뀜')
            publish.stamp_assets(out)
            two = (out / 'terminal.html').read_text(encoding='utf-8')
            ver = lambda s, n: re.search(rf'js/{n}\.js\?v=(\w+)', s)[1]
            self.assertNotEqual(ver(one, 'terminal-main'), ver(two, 'terminal-main'))
            self.assertEqual(ver(one, 'terminal-data'), ver(two, 'terminal-data'))
            for rel in ('pnl.html', 'study.html', 'js/pnl.js', 'js/study.js'):
                self.assertFalse((out / rel).exists(), rel)
            self.assertNotRegex(two, r'href="(pnl|study)\.html"')


if __name__ == '__main__':
    unittest.main()
