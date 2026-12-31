"""앞뒤 거래일 이름표: 주말이나 휴장이 끼면 '내일' 대신 날짜로 적는다"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_judge as J  # noqa: E402
import market_days as M  # noqa: E402
from collectors import kis  # noqa: E402


class LabelTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(M.next_label('2026-12-29', '2026-12-30'), '내일')
        self.assertEqual(M.next_label('2026-12-30', '2027-01-04'), '1/4(월)')
        self.assertEqual(M.next_label('2026-12-30', None), '다음 거래일')
        self.assertEqual(M.prev_label('2027-01-04', '2026-12-30'), '12/30(수)')
        self.assertEqual(M.prev_label('2026-12-30', '2026-12-29'), '어제')

    def test_asks_once_and_never_stops_the_send(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(M, 'CACHE', Path(t) / 'c' / 'n.json'):
            ask = mock.Mock(side_effect=OSError('끊김'))
            self.assertIsNone(M.next_open('2026-12-30', ask))              # 실패는 적어 두지 않는다
            ask = mock.Mock(return_value='2027-01-04')
            self.assertEqual([M.next_open('2026-12-30', ask) for _ in range(2)], ['2027-01-04'] * 2)
            self.assertEqual(ask.call_count, 1)

    def test_last_day_of_year_is_closed_though_a_business_day(self):
        out = [{'bass_dt': '20261231', 'bzdy_yn': 'Y', 'opnd_yn': 'N'}, {'bass_dt': '20270104', 'bzdy_yn': 'Y', 'opnd_yn': 'Y'}]
        s = mock.Mock()
        s.get.return_value.json.return_value = {'rt_cd': '0', 'output': out}
        self.assertEqual(kis.open_days(s, 't', '20261231'), {'2026-12-31': False, '2027-01-04': True})

    def test_judge_is_told_the_dates(self):
        with mock.patch.object(M, 'next_open', lambda d: '2027-01-04'), mock.patch.object(J, 'tdays', lambda d, n: ['2026-12-29', d]):
            t = J.calendar_note('2026-12-30')
        self.assertIn("'내일'이라고 쓰지 말고 '1/4(월)'", t)
        self.assertNotIn("'어제'라고", t)


if __name__ == '__main__':
    unittest.main(verbosity=1)
