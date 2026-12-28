import json
import tempfile
import unittest
from pathlib import Path

import build_study_daily as D


class StudyDailyTest(unittest.TestCase):
    def test_groups_by_day_and_drops_duplicates(self):
        row = {'key': 'rg-x', 'name': 'LS증권_홍길동_제목.pdf', 'sector': 'semi'}
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, '2026-01-01.json').write_text(json.dumps([row, {**row, 'dup': True}, {**row, 'skip': '이미 들어간 리포트'}]))
            Path(tmp, '2026-01-02.json').write_text(json.dumps([{**row, 'skip': '섹터 없음', 'sector': 'other'}]))
            days = D.build(Path(tmp))
        self.assertEqual([d['date'] for d in days], ['2026-01-02', '2026-01-01'])
        self.assertEqual([len(d['items']) for d in days], [1, 1])
        self.assertEqual((days[1]['items'][0]['house'], days[1]['items'][0]['state']), ('LS', 'wait'))
        self.assertIsNone(days[0]['items'][0]['sector'])

    def test_short_title_words_are_not_analysts(self):
        who = D.T.who({'key': 'rg-x', 'name': '유진투자증권_정의훈,_김세희_네이버_두나무,_승부수.pdf'}, {})
        self.assertEqual(who, ('유진', '정의훈·김세희', '네이버 두나무, 승부수'))

if __name__ == '__main__':
    unittest.main()
