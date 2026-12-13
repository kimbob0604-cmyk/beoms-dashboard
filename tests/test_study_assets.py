"""Study 배포본이 부르는 js·css 가 모두 배포 목록에 있는지. 2026-12-12 병합 때 ui.js, ui.css, ratios.js 가 빠져 공개 화면에서 404 가 났다."""
import re
import unittest

import publish_study as S


class StudyAssetsTest(unittest.TestCase):
    def test_every_script_and_style_is_published(self):
        page = (S.PUBLIC / 'study.html').read_text(encoding='utf-8')
        page = re.sub(r'\n<script src="js/(?:' + '|'.join(map(re.escape, S.DASH_ONLY)) + r')"></script>', '', page)
        used = {m.split('?')[0] for m in re.findall(r'(?:src|href)="((?:js|css)/[^"]+)"', page)}
        self.assertEqual(sorted(used - set(S.ASSETS)), [])

    def test_legacy_files_are_published(self):
        for rel in S.LEGACY:
            self.assertTrue((S.PUBLIC / rel).is_file(), rel)


if __name__ == '__main__':
    unittest.main()
