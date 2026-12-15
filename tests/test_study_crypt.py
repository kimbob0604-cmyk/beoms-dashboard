"""Study 배포본 잠금: 그림은 무손실 WebP 로 줄이고, 풀면 화소가 원본과 같아야 한다. 글 데이터는 바이트 그대로."""
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image, ImageDraw

import study_crypt as C


class StudyCryptTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src, out = d / 'src', d / 'out'
            (src / 'img').mkdir(parents=True)
            im = Image.new('RGB', (400, 300), 'white')
            ImageDraw.Draw(im).rectangle((20, 30, 200, 220), fill=(144, 0, 0))
            im.save(src / 'img' / 'a.png')
            (src / 'index.json').write_text('{"a": 1}')
            with mock.patch.multiple(C, SRC=src, CACHE=d / 'cache', SALT=d / 'salt'):
                for _ in range(2):   # 두 번째는 캐시를 쓴다. 배포 때처럼 출력 폴더는 비우고 시작
                    shutil.rmtree(out, ignore_errors=True)
                    n, size = C.encrypt_into(out, 'test-pass')
                    self.assertEqual(n, 2)
                key, _ = C._key('test-pass')

                def open_enc(rel):
                    b = (out / (rel + '.enc')).read_bytes()
                    return AESGCM(key).decrypt(b[:12], b[12:], None)

                png = open_enc('img/a.png')
                self.assertEqual(png[8:12], b'WEBP')
                self.assertLess(len(png), (src / 'img' / 'a.png').stat().st_size)
                self.assertEqual(Image.open(io.BytesIO(png)).convert('RGB').tobytes(), im.tobytes())
                self.assertEqual(open_enc('index.json'), b'{"a": 1}')
                self.assertTrue((out / 'lock.json').is_file())


if __name__ == '__main__':
    unittest.main()
