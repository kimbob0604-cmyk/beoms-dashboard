"""로그에서 키만 가리고 나머지는 그대로 두는지. 키는 전부 지어낸 값."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import logmask

DART = '0f' * 20


class MaskTest(unittest.TestCase):
    def mask(self, text, start=0):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'a.log'
            p.write_bytes(text.encode())
            n = logmask.mask_file(p, start)
            return n, p.read_bytes().decode()

    def test_masks_only_key(self):
        n, out = self.mask(f'실패: url: /api/list.json?crtfc_key={DART}&corp_code=001 (끝)\n')
        self.assertEqual((n, out), (1, f'실패: url: /api/list.json?crtfc_key={"*" * 40}&corp_code=001 (끝)\n'))

    def test_public_data_and_bot(self):
        n, out = self.mask(f'x?serviceKey={"Ab%2F" * 10}&YM=202611 https://api.telegram.org/bot12345678:{"A" * 35}/getMe')
        self.assertEqual(n, 2)
        self.assertNotIn('Ab%2F', out)
        self.assertTrue(out.endswith('/getMe') and '&YM=202611' in out)

    def test_start_offset_and_plain_text(self):
        head = f'crtfc_key={DART}\n'
        self.assertEqual(self.mask(head + '정상', len(head.encode())), (0, head + '정상'))
        self.assertEqual(self.mask('크기 1,234 crtfc_key=*** key=1')[0], 0)

    def test_missing_file_is_quiet(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(logmask.mask_file('/없는/파일.log'), 0)
        self.assertIn('FileNotFoundError', out.getvalue())


if __name__ == '__main__':
    unittest.main()
