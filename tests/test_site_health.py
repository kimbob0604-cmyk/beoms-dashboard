import unittest
from datetime import date
from unittest import mock

import site_health as S


class DateTest(unittest.TestCase):
    def test_weekend_does_not_count(self):
        self.assertEqual(S.weekdays_since(date(2026, 12, 11), date(2026, 12, 14)), 1)   # 금 → 월
        self.assertEqual(S.weekdays_since(date(2026, 12, 14), date(2026, 12, 14)), 0)

    def test_stamp_shapes(self):
        self.assertEqual(S.stamp_date('2026-11-16 01:26'), date(2026, 11, 16))
        self.assertIsNone(S.stamp_date(None))
        self.assertEqual(S.stamp_date('2026-12-14T20:00:00Z'), date(2026, 12, 15))


class LinkTest(unittest.TestCase):
    def test_only_static_links_inside_the_site(self):
        html = ('<a href="a.html#x">a</a><img src="img/b.png"><a href="https://other.test/c">c</a>'
                '<a href="#top">t</a><a href="/elsewhere/">e</a><script>x="<a href=\'${u}\'>"</script>')
        self.assertEqual(S.local_links(html, 'https://h.test/site/'),
                         ['https://h.test/site/a.html', 'https://h.test/site/img/b.png'])


class SiteTest(unittest.TestCase):
    PAGES = {'https://h.test/s/': (200, {}, b'<a href="gone.html">g</a>'),
             'https://h.test/s/gone.html': (404, {}, b''),
             'https://h.test/s/data.json': (200, {}, b'{"built": "2026-12-09T09:00"}')}

    def test_broken_link_and_stale_data(self):
        site = {'name': 's', 'url': 'https://h.test/s/', 'stamps': [{'file': 'data.json', 'key': 'built', 'max_weekdays': 1}]}
        with mock.patch.object(S, 'fetch', lambda url, method='GET', timeout=30: self.PAGES[url]):
            r = S.check_site(site, date(2026, 12, 14))
        self.assertFalse(r['ok'])
        self.assertEqual(len(r['problems']), 2)
        self.assertIn('2026-12-09', r['problems'][1])


if __name__ == '__main__':
    unittest.main()
