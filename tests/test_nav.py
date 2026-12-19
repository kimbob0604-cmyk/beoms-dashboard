import unittest

import sync_nav


class NavTest(unittest.TestCase):
    def test_all_pages_share_one_tab_row(self):
        diff = [p.name for p in sync_nav.pages() if sync_nav.synced(p) != p.read_text(encoding='utf-8')]
        self.assertEqual(diff, [], 'python3 sync_nav.py 로 맞추세요')

    def test_every_tab_page_exists(self):
        for href, _ in sync_nav.TABS:
            if href != './':
                self.assertTrue((sync_nav.PUBLIC / href).exists(), href)

    def test_four_top_tabs_and_one_on_each_row(self):
        self.assertEqual([g[0] for g in sync_nav.GROUPS], ['오늘', '신고가', '종목', '흐름'])
        for p in sync_nav.pages():
            s = p.read_text(encoding='utf-8')
            if '<nav class="tabs"' in s:
                self.assertEqual(s.count('class="tab tab-top'), 4, p.name)
                self.assertEqual(s.count('class="tab tab-top on"'), 1, p.name)
                self.assertEqual(s.count('class="tab tab-sub on"'), 1, p.name)

    def test_all_twenty_screens_accounted(self):
        html = sorted(p.name for p in sync_nav.PUBLIC.glob('*.html'))
        self.assertEqual(len(html), 20)
        covered = {href for href, _ in sync_nav.TABS if href != './'} | {'index.html'} | sync_nav.SKIP
        self.assertEqual(set(html), covered)


if __name__ == '__main__':
    unittest.main()
