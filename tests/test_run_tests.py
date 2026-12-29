"""배포 전 시험은 커밋된 시험만 고르는지."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import run_tests


class PickTest(unittest.TestCase):
    def test_untracked_test_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'tests').mkdir()
            for n in ('test_done.py', 'test_wip.py'):
                (root / 'tests' / n).write_text('')
            self.assertEqual(run_tests.names(root), ['test_done', 'test_wip'])      # git 저장소가 아니면 전부
            subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
            subprocess.run(['git', 'add', 'tests/test_done.py'], cwd=root, check=True)
            self.assertEqual(run_tests.names(root), ['test_done'])


if __name__ == '__main__':
    unittest.main()
