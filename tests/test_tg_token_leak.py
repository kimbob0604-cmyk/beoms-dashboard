"""텔레그램 연결이 실패해도 봇 토큰이 기록에 남지 않는지. 실제로 보내지 않고, 토큰은 지어낸 값."""
import contextlib
import io
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

import requests

import study_tg_brief
import tg_notify

SECRET = 'A' * 35
TOKEN = '12345678:' + SECRET
DOWN = requests.ConnectionError(f'Max retries exceeded with url: /bot{TOKEN}/sendMessage')


class TokenLeakTest(unittest.TestCase):
    def test_tg_notify(self):
        with mock.patch.object(tg_notify.requests, 'post', side_effect=DOWN):
            try:
                tg_notify.send('글', TOKEN, '1')
                self.fail('실패를 알려야 한다')
            except RuntimeError:
                out = traceback.format_exc()
        self.assertIn('텔레그램 연결 실패 (ConnectionError)', out)
        self.assertNotIn(SECRET, out)

    def test_study_brief_not_marked_sent(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            box = Path(d)
            (box / '2026-12-29.json').write_text('{}')
            with mock.patch.multiple(study_tg_brief, INBOX=box, load=lambda p: [{}], build=lambda day: ['글'],
                                     chunks=lambda L: L, key=lambda k: TOKEN), \
                    mock.patch.object(study_tg_brief.requests, 'post', side_effect=DOWN):
                code = study_tg_brief.send_day('2026-12-29', False, False)
            marks = list(box.glob('.sent-*'))
        self.assertEqual((code, marks), (1, []))
        self.assertIn('보내기 실패 ConnectionError', out.getvalue())
        self.assertNotIn(SECRET, out.getvalue())


if __name__ == '__main__':
    unittest.main()
