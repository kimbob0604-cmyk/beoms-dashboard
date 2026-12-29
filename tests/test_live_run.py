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

    def test_masks_keys_of_this_step_only(self):
        """성공, 실패, 시간 초과 모두 그 단계가 쓴 키를 가리고 종료 코드와 앞선 내용은 그대로 둔다 (키는 지어낸 값)"""
        import tempfile
        from pathlib import Path
        key = '0f' * 20
        say = f'print("주소 ?crtfc_key={key}&a=1", flush=True); '
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'live.log'
            with open(path, 'a', encoding='utf-8') as log:
                log.write('앞선 글\n')
                for tail, timeout, code in (('', 10, 0), ('raise SystemExit(3)', 10, 3), ('import time; time.sleep(30)', 1, 124)):
                    # 명령 줄도 로그에 남으므로 키는 실행할 때 이어 붙인다
                    src = say.replace(key, '" + "0f" * 20 + "') + tail
                    self.assertEqual(live.run(['-c', src], log, timeout=timeout), code)
                log.write('끝 글\n')
            out = path.read_text(encoding='utf-8')
        self.assertNotIn(key, out)
        self.assertEqual(out.count(f'crtfc_key={"*" * 40}&a=1'), 3)
        self.assertTrue(out.startswith('앞선 글\n') and out.endswith('끝 글\n'))


if __name__ == '__main__':
    unittest.main()
