"""KIS 토큰: 파일에 적힌 만료가 아니라 토큰 안의 실제 만료를 본다"""
import base64
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from collectors import kis


def jwt(exp):
    return 'h.' + base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).decode().rstrip('=') + '.s'


class TokenExpiry(unittest.TestCase):
    def cached(self, *rows):
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i, (tok, expires) in enumerate(rows):
                p = Path(d) / f'{i}.json'
                p.write_text(json.dumps({'token': tok, 'expires': expires}), encoding='utf-8')
                files.append(p)
            with mock.patch.object(kis, 'TOKEN_FILES', files):
                return kis._cached()

    def test_dead_token_is_skipped_even_if_file_says_alive(self):
        now = time.time()
        good = jwt(now + 7200)
        self.assertIsNone(self.cached((jwt(now - 60), now + 8000)))
        self.assertEqual(self.cached((jwt(now - 60), now + 8000), (good, now + 8000)), good)

    def test_unreadable_token_uses_file_time(self):
        now = time.time()
        self.assertEqual(self.cached(('opaque', now + 8000)), 'opaque')
        self.assertIsNone(self.cached(('opaque', now + 60)))


if __name__ == '__main__':
    unittest.main()
