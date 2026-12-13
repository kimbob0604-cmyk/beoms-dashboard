"""화면이 부르는 css·js 가 실제로 있고, 자료 파일이 배포 목록에 있는지. 공통 UI(ui.js)가 화면 스크립트보다 먼저 붙는지."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / 'public'
sys.path.insert(0, str(ROOT))
import publish  # noqa: E402

PAGES = [p for p in PUBLIC.glob('*.html') if 'js/util.js' in p.read_text(encoding='utf-8')]


def scripts(page):
    return re.findall(r'<script src="js/([^"?]+)', page.read_text(encoding='utf-8'))


class UiAssetTest(unittest.TestCase):
    def test_every_referenced_asset_exists(self):
        for page in PUBLIC.glob('*.html'):
            for ref in re.findall(r'(?:src|href)="((?:js|css)/[^"?]+)', page.read_text(encoding='utf-8')):
                self.assertTrue((PUBLIC / ref).is_file(), f'{page.name}: {ref}')

    def test_ui_loads_right_after_util_on_every_page(self):
        self.assertGreaterEqual(len(PAGES), 18)
        for page in PAGES:
            s = scripts(page)
            want = 'state.js' if page.name == 'study.html' else 'ui.js'      # Study 배포본은 혼자 도는 state.js (publish_study.py)
            self.assertEqual(s[s.index('util.js') + 1], want, page.name)
            self.assertIn('css/' + want[:-3] + '.css', page.read_text(encoding='utf-8'), page.name)

    def test_ratios_loads_before_stock_panel(self):
        for page in PAGES:
            s = scripts(page)
            if 'stock.js' in s:
                self.assertLess(s.index('ratios.js'), s.index('stock.js'), page.name)

    def test_ui_reaches_the_shared_object(self):
        util = (PUBLIC / 'js' / 'util.js').read_text(encoding='utf-8')
        ui = (PUBLIC / 'js' / 'ui.js').read_text(encoding='utf-8')
        self.assertIn('const U = ', util)                  # const 는 window 에 안 붙는다
        self.assertNotIn('window.U)', ui)                  # 그래서 window.U 로 보면 오류 띠·알림이 조용히 꺼진다
        self.assertIn('U.on(onLoad)', ui)

    def test_ratios_data_is_published(self):
        self.assertIn('ratios.json', publish.FILES)


if __name__ == '__main__':
    unittest.main(verbosity=1)
