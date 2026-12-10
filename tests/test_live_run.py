"""live.run — 멈춘 하위 스크립트를 상한 시간에 끊는다 (2026-11-28 collect_earn.py posts 가 3시간 멈춰 느린 수집 전부가 막혔다)"""
import unittest

import live


class RunTimeoutTest(unittest.TestCase):
    def test_cut_returns_124_and_logs(self):
        import tempfile
        with tempfile.TemporaryFile('w+', encoding='utf-8') as log:
            self.assertEqual(live.run(['-c', 'import time; time.sleep(30)'], log, timeout=1), 124)
            self.assertEqual(live.run(['-c', 'print("ok")'], log, timeout=10), 0)
            log.seek(0)
            out = log.read()
        self.assertIn('1초가 넘어 끊음', out)
        self.assertIn('ok', out)


if __name__ == '__main__':
    unittest.main()
