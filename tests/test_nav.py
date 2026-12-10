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

    def test_one_tab_on(self):
        for p in sync_nav.pages():
            s = p.read_text(encoding='utf-8')
            if '<nav class="tabs">' in s:
                self.assertEqual(s.count('class="tab on"'), 1, p.name)


if __name__ == '__main__':
    unittest.main()
